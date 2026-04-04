"""Core game state, turn resolution, and win conditions."""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Set, Tuple

from .grid import Grid, Pos
from .scanner import detect_enemies, detect_hazards, scan_radius
from .ships import compute_ship_sizes


class MoveResult(str, Enum):
    MOVED = "moved"
    BLOCKED = "blocked"
    HELD = "held"
    FRIENDLY_COLLISION = "friendly_collision"
    SLOWED = "slowed"  # movement penalty — cube was forced to hold due to low credits


DIRECTIONS: Dict[str, Tuple[int, int, int]] = {
    "+x": (1, 0, 0),
    "-x": (-1, 0, 0),
    "+y": (0, 1, 0),
    "-y": (0, -1, 0),
    "+z": (0, 0, 1),
    "-z": (0, 0, -1),
    "hold": (0, 0, 0),
}


@dataclass
class Cube:
    """A single cube belonging to a player."""
    cube_id: str
    position: Pos
    player: int  # 0 or 1
    last_move_result: MoveResult = MoveResult.HELD
    alive: bool = True
    move_credits: float = 1.0  # movement credit accumulator for large-ship penalty


@dataclass
class Event:
    """A game event from a turn."""
    type: str
    cube_id: Optional[str] = None
    position: Optional[Pos] = None
    player: Optional[int] = None


@dataclass
class GameState:
    """Full game state."""

    game_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    grid: Grid = field(default_factory=Grid)
    cubes: Dict[str, Cube] = field(default_factory=dict)
    turn: int = 0
    turn_limit: int = 200
    starting_cube_count: int = 20
    cubes_destroyed: Dict[int, int] = field(default_factory=lambda: {0: 0, 1: 0})
    events: List[Event] = field(default_factory=list)
    game_over: bool = False
    winner: Optional[int] = None
    win_reason: Optional[str] = None

    def player_cubes(self, player: int) -> Dict[str, Cube]:
        """Get all alive cubes for a player."""
        return {cid: c for cid, c in self.cubes.items() if c.player == player and c.alive}

    def player_positions(self, player: int) -> Set[Pos]:
        """Get positions of all alive cubes for a player."""
        return {c.position for c in self.cubes.values() if c.player == player and c.alive}

    def player_cube_count(self, player: int) -> int:
        """Count alive cubes for a player."""
        return sum(1 for c in self.cubes.values() if c.player == player and c.alive)


def create_game(
    grid_size: Tuple[int, int, int] = (32, 32, 32),
    starting_cubes: int = 20,
    turn_limit: int = 200,
    num_hazards: int = 50,
    seed: Optional[int] = None,
) -> GameState:
    """Create a new game with cubes placed in opposite corners."""
    if seed is not None:
        random.seed(seed)

    grid = Grid(size=grid_size, num_hazards=num_hazards)
    state = GameState(grid=grid, turn_limit=turn_limit, starting_cube_count=starting_cubes)

    # Place cubes for player 0 near (0,0,0) and player 1 near opposite corner
    p0_cubes = _place_cluster(grid, (1, 1, 1), starting_cubes, set())
    p0_positions = {c for c in p0_cubes}
    p1_corner = (grid.size[0] - 2, grid.size[1] - 2, grid.size[2] - 2)
    p1_cubes = _place_cluster(grid, p1_corner, starting_cubes, p0_positions)

    all_positions = p0_positions | set(p1_cubes)
    grid.place_hazards(exclude=all_positions)

    cube_counter = 0
    for pos in p0_cubes:
        cid = f"p0_c{cube_counter}"
        state.cubes[cid] = Cube(cube_id=cid, position=pos, player=0)
        cube_counter += 1

    cube_counter = 0
    for pos in p1_cubes:
        cid = f"p1_c{cube_counter}"
        state.cubes[cid] = Cube(cube_id=cid, position=pos, player=1)
        cube_counter += 1

    return state


def _place_cluster(grid: Grid, center: Pos, count: int, exclude: Set[Pos]) -> list[Pos]:
    """Place cubes as dispersed squads of ~5 near corner.

    Instead of one tight blob, creates groups of 5 cubes spaced ~4 cells apart.
    This avoids the movement penalty from spawning as a single massive ship.
    """
    from collections import deque
    squad_size = 5
    num_squads = (count + squad_size - 1) // squad_size
    placed: list[Pos] = []
    used: Set[Pos] = set(exclude)

    # Generate squad centers spread around the corner
    # Direction: toward center of grid from the spawn corner
    dx = 1 if center[0] < grid.size[0] // 2 else -1
    dy = 1 if center[1] < grid.size[1] // 2 else -1
    dz = 1 if center[2] < grid.size[2] // 2 else -1
    offsets = [
        (0, 0, 0), (5, 0, 0), (0, 5, 0), (0, 0, 5),
        (5, 5, 0), (5, 0, 5), (0, 5, 5), (5, 5, 5),
        (3, 3, 0), (3, 0, 3), (0, 3, 3), (3, 3, 3),
    ]

    for i in range(min(num_squads, len(offsets))):
        ox, oy, oz = offsets[i]
        squad_center = (center[0] + ox * dx, center[1] + oy * dy, center[2] + oz * dz)
        # Clamp to grid
        squad_center = (
            min(max(squad_center[0], 0), grid.size[0] - 1),
            min(max(squad_center[1], 0), grid.size[1] - 1),
            min(max(squad_center[2], 0), grid.size[2] - 1),
        )
        # BFS to place squad_size cubes around this center
        remaining = min(squad_size, count - len(placed))
        queue = deque([squad_center])
        visited: Set[Pos] = set()
        visited.add(squad_center)
        while queue and remaining > 0:
            pos = queue.popleft()
            if grid.in_bounds(pos) and pos not in used:
                placed.append(pos)
                used.add(pos)
                remaining -= 1
            for neighbor in Grid.adjacent_positions(pos):
                if neighbor not in visited and grid.in_bounds(neighbor):
                    visited.add(neighbor)
                    queue.append(neighbor)

    return placed[:count]


def resolve_turn(
    state: GameState,
    p0_moves: Dict[str, str],
    p1_moves: Dict[str, str],
) -> List[Event]:
    """Resolve a single turn. All moves are simultaneous.

    Returns events generated this turn.
    """
    state.turn += 1
    state.events.clear()
    events: List[Event] = []

    # ── Step 1: Compute ship sizes BEFORE any moves ──────────────────────────
    p0_positions_before = state.player_positions(0)
    p1_positions_before = state.player_positions(1)
    p0_ship_sizes_before = compute_ship_sizes(p0_positions_before)
    p1_ship_sizes_before = compute_ship_sizes(p1_positions_before)

    # Build cube_id → ship_size_at_turn_start mapping (for combat resolution)
    cube_ship_size_before: Dict[str, int] = {}
    for cid, cube in state.cubes.items():
        if not cube.alive:
            continue
        if cube.player == 0:
            cube_ship_size_before[cid] = p0_ship_sizes_before.get(cube.position, 1)
        else:
            cube_ship_size_before[cid] = p1_ship_sizes_before.get(cube.position, 1)

    # ── Step 2: Update movement credits BEFORE processing moves ──────────────
    for cid, cube in state.cubes.items():
        if not cube.alive:
            continue
        ship_sz = cube_ship_size_before[cid]
        credit_gain = min(1.0, 5.0 / ship_sz)
        cube.move_credits = min(1.0, cube.move_credits + credit_gain)

    # ── Step 3: Collect intended moves ───────────────────────────────────────
    all_moves: Dict[str, str] = {}
    for cid, cube in state.cubes.items():
        if not cube.alive:
            continue
        if cube.player == 0:
            all_moves[cid] = p0_moves.get(cid, "hold")
        else:
            all_moves[cid] = p1_moves.get(cid, "hold")

    # ── Step 4: Apply movement penalty — force slow cubes to hold ────────────
    for cid, direction in all_moves.items():
        cube = state.cubes[cid]
        if direction != "hold" and cube.move_credits < 1.0:
            all_moves[cid] = "hold"
            cube.last_move_result = MoveResult.SLOWED

    # Compute intended destinations
    intended: Dict[str, Pos] = {}
    for cid, direction in all_moves.items():
        cube = state.cubes[cid]
        delta = DIRECTIONS.get(direction, (0, 0, 0))
        dest = (cube.position[0] + delta[0], cube.position[1] + delta[1], cube.position[2] + delta[2])
        intended[cid] = dest

    # ── Step 5: Check blocked moves (out of bounds or hazard) ────────────────
    for cid in list(intended.keys()):
        cube = state.cubes[cid]
        dest = intended[cid]
        if all_moves[cid] == "hold":
            # Only set HELD if not already marked SLOWED
            if cube.last_move_result != MoveResult.SLOWED:
                cube.last_move_result = MoveResult.HELD
            intended[cid] = cube.position
        elif not state.grid.is_passable(dest):
            cube.last_move_result = MoveResult.BLOCKED
            intended[cid] = cube.position
        else:
            cube.last_move_result = MoveResult.MOVED

    # ── Step 6: Detect friendly collisions ───────────────────────────────────
    # Two friendly cubes targeting the same cell → both stay
    dest_groups: Dict[Tuple[int, Pos], List[str]] = {}
    for cid, dest in intended.items():
        cube = state.cubes[cid]
        key = (cube.player, dest)
        dest_groups.setdefault(key, []).append(cid)

    for (player, dest), cids in dest_groups.items():
        if len(cids) > 1:
            for cid in cids:
                cube = state.cubes[cid]
                if intended[cid] != cube.position:
                    cube.last_move_result = MoveResult.FRIENDLY_COLLISION
                    intended[cid] = cube.position

    # ── Step 7: Deposit wakes before moving ──────────────────────────────────
    for cid, dest in intended.items():
        cube = state.cubes[cid]
        if cube.alive and dest != cube.position:
            state.grid.deposit_wake(cube.position, cube.player, state.turn)

    # ── Step 8: Apply moves ──────────────────────────────────────────────────
    for cid, dest in intended.items():
        cube = state.cubes[cid]
        if cube.alive:
            if dest != cube.position:
                # Deduct movement credit only for actual moves
                cube.move_credits -= 1.0
            cube.position = dest

    # ── Step 9: Resolve enemy collisions (asymmetric combat) ─────────────────
    # Larger ship's cube survives; equal ships = mutual destruction
    position_map: Dict[Pos, List[str]] = {}
    for cid, cube in state.cubes.items():
        if cube.alive:
            position_map.setdefault(cube.position, []).append(cid)

    for pos, cids in position_map.items():
        players_present = {state.cubes[cid].player for cid in cids}
        if len(players_present) <= 1:
            continue  # no enemy collision

        # Group by player
        by_player: Dict[int, List[str]] = {}
        for cid in cids:
            p = state.cubes[cid].player
            by_player.setdefault(p, []).append(cid)

        # Determine the largest ship size among all cubes here
        max_size = max(cube_ship_size_before.get(cid, 1) for cid in cids)

        # Mark survivors: only cubes from the largest ship AND no tie with another player
        # Count how many distinct players have a cube with max_size
        players_at_max = {
            state.cubes[cid].player
            for cid in cids
            if cube_ship_size_before.get(cid, 1) == max_size
        }

        for cid in cids:
            cube = state.cubes[cid]
            cube_size = cube_ship_size_before.get(cid, 1)
            opponent_max = max(
                (cube_ship_size_before.get(oid, 1) for oid in cids if state.cubes[oid].player != cube.player),
                default=0,
            )
            if cube_size > opponent_max:
                # This cube wins — record combat_win event, do NOT destroy
                events.append(Event(
                    type="combat_win",
                    cube_id=cid,
                    position=pos,
                    player=cube.player,
                ))
            else:
                # This cube loses or ties — destroy it
                cube.alive = False
                enemy_player = 1 - cube.player
                state.cubes_destroyed[enemy_player] += 1
                events.append(Event(
                    type="cube_destroyed",
                    cube_id=cid,
                    position=pos,
                    player=cube.player,
                ))

    # ── Step 10: Resource collection ─────────────────────────────────────────
    new_cubes: List[Cube] = []
    for cid, cube in list(state.cubes.items()):
        if not cube.alive:
            continue
        if cube.position in state.grid.resources:
            state.grid.resources.discard(cube.position)
            spawn_pos = _find_empty_adjacent(state, cube.position)
            if spawn_pos:
                new_id = f"p{cube.player}_c{_next_cube_id(state, cube.player)}"
                new_cube = Cube(
                    cube_id=new_id, position=spawn_pos, player=cube.player,
                    last_move_result=MoveResult.HELD,
                )
                new_cubes.append(new_cube)
                events.append(Event(type="cube_spawned", cube_id=new_id, position=spawn_pos, player=cube.player))
    for nc in new_cubes:
        state.cubes[nc.cube_id] = nc

    # Spawn resources
    occupied = {c.position for c in state.cubes.values() if c.alive}
    state.grid.spawn_resources(state.turn, occupied)

    # Cleanup old wakes
    state.grid.cleanup_wakes(state.turn)

    # Check win conditions
    _check_win(state)

    state.events = events
    return events


def _find_empty_adjacent(state: GameState, pos: Pos) -> Optional[Pos]:
    """Find an empty adjacent cell for spawning."""
    occupied = {c.position for c in state.cubes.values() if c.alive}
    for neighbor in Grid.adjacent_positions(pos):
        if state.grid.is_passable(neighbor) and neighbor not in occupied:
            return neighbor
    return None


def _next_cube_id(state: GameState, player: int) -> int:
    """Get next cube ID number for a player."""
    prefix = f"p{player}_c"
    max_id = -1
    for cid in state.cubes:
        if cid.startswith(prefix):
            try:
                num = int(cid[len(prefix):])
                max_id = max(max_id, num)
            except ValueError:
                pass
    return max_id + 1


def _check_win(state: GameState) -> None:
    """Check if a win condition has been met."""
    p0_count = state.player_cube_count(0)
    p1_count = state.player_cube_count(1)
    threshold = state.starting_cube_count * 0.5

    if p0_count < threshold and p1_count < threshold:
        # Both below threshold — whoever has more wins, or draw
        if p0_count != p1_count:
            state.game_over = True
            state.winner = 0 if p0_count > p1_count else 1
            state.win_reason = "attrition"
        else:
            state.game_over = True
            state.winner = None  # draw
            state.win_reason = "mutual_attrition"
    elif p0_count < threshold:
        state.game_over = True
        state.winner = 1
        state.win_reason = "attrition"
    elif p1_count < threshold:
        state.game_over = True
        state.winner = 0
        state.win_reason = "attrition"
    elif state.turn >= state.turn_limit:
        state.game_over = True
        if p0_count != p1_count:
            state.winner = 0 if p0_count > p1_count else 1
        else:
            state.winner = None
        state.win_reason = "turn_limit"


def build_turn_payload(state: GameState, player: int) -> dict:
    """Build the JSON payload sent to an agent's /turn endpoint."""
    cubes = state.player_cubes(player)
    own_positions = state.player_positions(player)
    enemy_positions = state.player_positions(1 - player)

    own_ship_sizes = compute_ship_sizes(own_positions)
    enemy_ship_sizes = compute_ship_sizes(enemy_positions)

    # Compute scan radii (sublinear) separately from ship sizes (signature stays linear)
    own_scan_radii = {pos: scan_radius(size) for pos, size in own_ship_sizes.items()}
    # enemy_ship_sizes used as-is for signature radius (linear)

    detected = detect_enemies(own_positions, own_scan_radii, enemy_positions, enemy_ship_sizes)
    detected_haz = detect_hazards(own_positions, own_scan_radii, state.grid.hazards)

    # Visible resources: union of resources visible from any own cube
    visible_res: set[Pos] = set()
    for pos in own_positions:
        visible_res.update(state.grid.visible_resources(pos))

    # Detected wakes: use scan_radius (not raw ship_size) for wake visibility
    seen_wakes: dict[tuple, dict] = {}  # keyed by position to deduplicate
    for pos in own_positions:
        sr = own_scan_radii.get(pos, 1)
        for w in state.grid.get_visible_wakes(pos, sr, state.turn, exclude_player=player):
            wake_key = tuple(w["position"])
            if wake_key not in seen_wakes or w["age"] < seen_wakes[wake_key]["age"]:
                seen_wakes[wake_key] = {"position": w["position"], "age": w["age"]}
    detected_wakes = list(seen_wakes.values())

    # Player-specific events
    player_events = []
    for ev in state.events:
        if ev.player == player:
            entry: dict = {"type": ev.type}
            if ev.cube_id:
                entry["cube_id"] = ev.cube_id
            if ev.position:
                entry["position"] = list(ev.position)
            player_events.append(entry)
        elif ev.type == "cube_destroyed" and ev.player == (1 - player):
            # Report enemy destruction without cube_id
            player_events.append({"type": "enemy_destroyed", "position": list(ev.position) if ev.position else None})
        elif ev.type == "combat_win" and ev.player == (1 - player):
            # Enemy won a fight — omit from player's view (they only see enemy_destroyed)
            pass

    p_cubes_remaining = state.player_cube_count(player)

    return {
        "game_id": state.game_id,
        "turn": state.turn,
        "your_cubes": [
            {
                "cube_id": c.cube_id,
                "position": list(c.position),
                "ship_size": own_ship_sizes.get(c.position, 1),
                "scan_radius": own_scan_radii.get(c.position, 1),
                "last_move_result": c.last_move_result.value,
            }
            for c in cubes.values()
        ],
        "detected_enemies": [{"position": list(p)} for p in detected],
        "detected_wakes": detected_wakes,
        "detected_hazards": [list(p) for p in detected_haz],
        "resources": [list(p) for p in visible_res],
        "score": {
            "your_cubes_remaining": p_cubes_remaining,
            "enemy_cubes_destroyed": state.cubes_destroyed[player],
            "your_cubes_lost": state.starting_cube_count - p_cubes_remaining,
        },
        "events": player_events,
    }


def build_game_start_payload(state: GameState, player: int) -> dict:
    """Build the JSON payload sent to an agent's /game_start endpoint."""
    cubes = state.player_cubes(player)
    return {
        "game_id": state.game_id,
        "grid_size": list(state.grid.size),
        "your_cubes": [{"cube_id": c.cube_id, "position": list(c.position)} for c in cubes.values()],
        "starting_cube_count": state.starting_cube_count,
        "turn_limit": state.turn_limit,
    }


def build_game_end_payload(state: GameState, player: int) -> dict:
    """Build the JSON payload sent to an agent's /game_end endpoint."""
    if state.winner is None:
        result = "draw"
    elif state.winner == player:
        result = "win"
    else:
        result = "loss"

    return {
        "game_id": state.game_id,
        "result": result,
        "reason": state.win_reason or "unknown",
        "final_turn": state.turn,
        "your_cubes_remaining": state.player_cube_count(player),
        "enemy_cubes_destroyed": state.cubes_destroyed[player],
    }
