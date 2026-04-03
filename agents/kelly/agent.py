"""Kelly — StarCubes heuristic agent.

Strategy: scout, track, chase, pincer.

Phases:
  1. Scout (no enemy detected): Fragment into lone scouts, spread across the grid
  2. Track (enemy detected directly): Converge toward known enemy positions
  3. Follow wake (no enemy but wakes visible): Hunt using enemy trail data
  4. Converge (stale intel): Head toward last-known enemy area

Always grabs resources when adjacent.

Kelly is a reference heuristic agent — no LLM required, runs fast.
Use this as your starting point to build something better!
"""

from __future__ import annotations

import math
import random
from typing import Any

from fastapi import FastAPI

app = FastAPI(title="StarCubes Kelly Agent")

# All valid move directions in a 3D grid
DIRECTIONS = {
    "+x": (1, 0, 0), "-x": (-1, 0, 0),
    "+y": (0, 1, 0), "-y": (0, -1, 0),
    "+z": (0, 0, 1), "-z": (0, 0, -1),
    "hold": (0, 0, 0),
}

Pos = tuple[int, int, int]


class GameMemory:
    """Tracks all per-game state across turns.

    One instance per game_id. Stores discovered hazards, enemy sightings,
    and per-cube sweep targets so the agent can make informed decisions
    even when the enemy is not currently visible.
    """

    def __init__(self, grid_size: list[int], starting_cubes: int):
        self.grid_size = tuple(grid_size)        # (x, y, z) max extents
        self.starting_cubes = starting_cubes
        self.known_hazards: set[Pos] = set()     # impassable cells we've discovered
        self.last_enemy_positions: list[Pos] = []  # current turn's enemy detections
        self.enemy_history: list[list[Pos]] = []   # last 10 turns of enemy sightings
        self.explored: set[Pos] = set()            # cells we've visited
        self.turn = 0
        # Per-cube sweep targets: when scouting, each cube heads toward a target
        self.sweep_targets: dict[str, tuple] = {}
        self.detected_wakes: list[dict] = []       # current turn's visible wakes
        # Last known enemy centroid (extrapolated from sightings or wakes)
        self.last_known_enemy_area: Pos | None = None

    def update(self, payload: dict) -> None:
        """Called each turn to update memory from the server's payload."""
        self.turn = payload.get("turn", self.turn + 1)

        # Track every cell we've visited (for smarter scouting)
        for cube in payload.get("your_cubes", []):
            self.explored.add(tuple(cube["position"]))

        # Accumulate discovered hazards
        for h in payload.get("detected_hazards", []):
            self.known_hazards.add(tuple(h))

        # Record enemy positions this turn
        enemies = [tuple(e["position"]) for e in payload.get("detected_enemies", [])]
        self.last_enemy_positions = enemies
        self.enemy_history.append(enemies)
        if len(self.enemy_history) > 10:
            self.enemy_history.pop(0)

        # Track wakes (enemy movement trails)
        self.detected_wakes = payload.get("detected_wakes", [])

        # Update last-known enemy area for use when we lose sight
        if enemies:
            # Direct sighting — compute centroid
            cx = sum(e[0] for e in enemies) // len(enemies)
            cy = sum(e[1] for e in enemies) // len(enemies)
            cz = sum(e[2] for e in enemies) // len(enemies)
            self.last_known_enemy_area = (cx, cy, cz)
        elif self.detected_wakes:
            # No direct sighting but wakes are visible — use freshest wake position
            # A wake with age=0 or age=1 is very fresh; use it as a movement target
            freshest = min(self.detected_wakes, key=lambda w: w.get("age", 99))
            self.last_known_enemy_area = tuple(freshest["position"])


# Global game registry: maps game_id → GameMemory
games: dict[str, GameMemory] = {}


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def dist(a: Pos, b: Pos) -> float:
    """Euclidean distance between two 3D positions."""
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def add_pos(a: Pos, delta: tuple[int, int, int]) -> Pos:
    """Add a direction delta to a position."""
    return (a[0] + delta[0], a[1] + delta[1], a[2] + delta[2])


def in_bounds(pos: Pos, grid_size: tuple[int, int, int]) -> bool:
    """Check if a position is within the grid boundaries."""
    return all(0 <= pos[i] < grid_size[i] for i in range(3))


# ---------------------------------------------------------------------------
# Movement helpers
# ---------------------------------------------------------------------------

def best_direction_toward(
    pos: Pos, target: Pos, grid_size: tuple, hazards: set[Pos], occupied: set[Pos]
) -> str:
    """Choose the direction that moves closest to target.

    Avoids:
    - Out-of-bounds moves
    - Known hazards
    - Cells occupied by friendly cubes (to avoid friendly_collision)

    Returns "hold" if no better move exists.
    """
    best_dir = "hold"
    best_dist = dist(pos, target)

    candidates = list(DIRECTIONS.items())
    random.shuffle(candidates)  # shuffle for tiebreaking variety

    for dir_name, delta in candidates:
        if dir_name == "hold":
            continue
        new_pos = add_pos(pos, delta)
        if not in_bounds(new_pos, grid_size):
            continue
        if new_pos in hazards:
            continue
        if new_pos in occupied:  # avoid friendly collision
            continue
        d = dist(new_pos, target)
        if d < best_dist:
            best_dist = d
            best_dir = dir_name

    return best_dir


def pick_sweep_target(grid_size: tuple, explored: set[Pos]) -> Pos:
    """Pick a target in an unexplored area of the grid.

    Generates 5 random candidates and picks the one farthest
    from cells we've already visited — biases scouting toward
    unexplored regions.
    """
    candidates = [
        (
            random.randint(0, grid_size[0] - 1),
            random.randint(0, grid_size[1] - 1),
            random.randint(0, grid_size[2] - 1),
        )
        for _ in range(5)
    ]

    if not explored:
        return random.choice(candidates)

    # Sample a subset of explored positions to avoid O(n*m) cost
    explored_sample = random.sample(list(explored), min(50, len(explored)))

    best_candidate = candidates[0]
    best_score = -1.0
    for c in candidates:
        # Score = distance to nearest explored cell (higher = more unexplored)
        min_dist = min(dist(c, e) for e in explored_sample)
        if min_dist > best_score:
            best_score = min_dist
            best_candidate = c
    return best_candidate


def scatter_direction(
    pos: Pos, cube_id: str, mem: GameMemory, grid_size: tuple, hazards: set[Pos]
) -> str:
    """Move toward this cube's assigned sweep target.

    Each cube gets its own target. When it gets within 3 cells of the
    target, a new unexplored target is assigned. This spreads cubes
    systematically across the grid to find the enemy.
    """
    target = mem.sweep_targets.get(cube_id)
    # Assign or reassign target when close or missing
    if target is None or dist(pos, target) < 3.0:
        target = pick_sweep_target(grid_size, mem.explored)
        mem.sweep_targets[cube_id] = target

    return best_direction_toward(pos, target, grid_size, hazards, set())


# ---------------------------------------------------------------------------
# Core decision logic
# ---------------------------------------------------------------------------

def decide_moves(payload: dict, mem: GameMemory) -> list[dict]:
    """Decide moves for all cubes this turn."""
    cubes = payload.get("your_cubes", [])
    enemies = mem.last_enemy_positions
    resources = [tuple(r) for r in payload.get("resources", [])]
    grid_size = mem.grid_size

    # Track positions claimed this turn (to prevent friendly collisions)
    occupied = {tuple(c["position"]) for c in cubes}

    moves = []
    resource_claimed: set[Pos] = set()

    # ---------------------------------------------------------------------------
    # Phase selection
    # ---------------------------------------------------------------------------
    # Choose strategy based on what we know this turn:
    if mem.last_enemy_positions:
        phase = "track"         # We see enemies — engage directly
    elif mem.detected_wakes:
        phase = "follow_wake"   # No sight but we see movement trails — hunt
    elif mem.last_known_enemy_area and mem.turn < 100:
        phase = "converge"      # Stale intel — head toward last known area
    else:
        phase = "scout"         # Nothing — spread out and search

    # Process smaller ships first (lone scouts before groups)
    cube_list = sorted(cubes, key=lambda c: c.get("ship_size", 1))

    for cube in cube_list:
        cid = cube["cube_id"]
        pos = tuple(cube["position"])
        ship_size = cube.get("ship_size", 1)

        # ---------------------------------------------------------------------------
        # Resource priority: always grab if adjacent
        # ---------------------------------------------------------------------------
        target_resource = None
        for r in resources:
            # Resources are visible only when ≤1.5 Euclidean distance away
            if r not in resource_claimed and dist(pos, r) <= 1.5:
                target_resource = r
                break

        if target_resource:
            # Move onto the resource cell (spawns a new cube adjacent to us)
            resource_claimed.add(target_resource)
            direction = best_direction_toward(pos, target_resource, grid_size, mem.known_hazards, set())
            moves.append({"cube_id": cid, "direction": direction})
            new_pos = add_pos(pos, DIRECTIONS[direction])
            occupied.discard(pos)
            occupied.add(new_pos)
            continue

        # ---------------------------------------------------------------------------
        # Phase-based movement
        # ---------------------------------------------------------------------------

        if phase == "scout":
            # No intel. Spread out and cover ground systematically.
            direction = scatter_direction(pos, cid, mem, grid_size, mem.known_hazards)

        elif phase == "follow_wake":
            # Enemy was recently here. Use wake trails to track them.
            wakes = mem.detected_wakes
            if wakes:
                # Score wakes: prefer fresh (low age) and close
                # age=0 means enemy was here this turn; age=3 is the max
                best_wake = min(
                    wakes,
                    key=lambda w: w.get("age", 99) * 5 + dist(pos, tuple(w["position"]))
                )
                wake_pos = tuple(best_wake["position"])
                direction = best_direction_toward(pos, wake_pos, grid_size, mem.known_hazards, occupied)
            else:
                direction = scatter_direction(pos, cid, mem, grid_size, mem.known_hazards)

        elif phase == "converge":
            # We saw the enemy some turns ago. Converge on their last known area.
            target = mem.last_known_enemy_area
            if target:
                direction = best_direction_toward(pos, target, grid_size, mem.known_hazards, occupied)
            else:
                direction = scatter_direction(pos, cid, mem, grid_size, mem.known_hazards)

        elif phase == "track":
            # Active enemy contact. Move toward nearest enemy.
            if enemies:
                closest_enemy = min(enemies, key=lambda e: dist(pos, e))
                d = dist(pos, closest_enemy)

                if d <= 2.0:
                    # Very close — move straight into them (combat range)
                    # Note: avoid occupied set here to allow intentional collisions
                    direction = best_direction_toward(
                        pos, closest_enemy, grid_size, mem.known_hazards, set()
                    )
                elif ship_size == 1 and d > 5:
                    # Lone scout far from enemy — use axis-aligned approach for speed
                    # Find the dominant axis toward enemy
                    dx = closest_enemy[0] - pos[0]
                    dy = closest_enemy[1] - pos[1]
                    dz = closest_enemy[2] - pos[2]
                    axes = [
                        (abs(dx), "+x" if dx > 0 else "-x"),
                        (abs(dy), "+y" if dy > 0 else "-y"),
                        (abs(dz), "+z" if dz > 0 else "-z"),
                    ]
                    axes.sort(reverse=True)
                    direction = axes[0][1]
                    new_pos = add_pos(pos, DIRECTIONS[direction])
                    # Fall back to second axis if blocked
                    if not in_bounds(new_pos, grid_size) or new_pos in mem.known_hazards:
                        direction = axes[1][1] if len(axes) > 1 else "hold"
                else:
                    # Normal approach with collision avoidance
                    direction = best_direction_toward(
                        pos, closest_enemy, grid_size, mem.known_hazards, occupied
                    )
            else:
                direction = scatter_direction(pos, cid, mem, grid_size, mem.known_hazards)
        else:
            direction = "hold"

        moves.append({"cube_id": cid, "direction": direction})
        new_pos = add_pos(pos, DIRECTIONS[direction])
        occupied.discard(pos)
        occupied.add(new_pos)

    return moves


# ---------------------------------------------------------------------------
# FastAPI endpoints — the Agent API
# ---------------------------------------------------------------------------

@app.post("/game_start")
async def game_start(payload: dict[str, Any]) -> dict[str, str]:
    """Called once when a game begins.

    Initialize per-game memory. Return {"status": "ok"}.
    """
    game_id = payload["game_id"]
    games[game_id] = GameMemory(payload["grid_size"], payload["starting_cube_count"])
    return {"status": "ok"}


@app.post("/turn")
async def turn(payload: dict[str, Any]) -> dict[str, Any]:
    """Called every turn. Must respond within 30 seconds.

    Update memory, decide moves, return move list + optional thoughts.
    """
    game_id = payload["game_id"]
    mem = games.get(game_id)
    if not mem:
        # Fallback if game_start was missed
        mem = GameMemory([32, 32, 32], 20)
        games[game_id] = mem

    mem.update(payload)
    moves = decide_moves(payload, mem)

    # Generate human-readable thoughts for the replay viewer
    enemies = mem.last_enemy_positions
    wakes = mem.detected_wakes
    if enemies:
        thoughts = f"Turn {mem.turn}: TRACKING {len(enemies)} enemies. Closest at {enemies[0]}. Engaging."
    elif wakes:
        freshest = min(wakes, key=lambda w: w.get("age", 99))
        thoughts = f"Turn {mem.turn}: FOLLOWING {len(wakes)} wake trails. Freshest age={freshest.get('age', 0)} at {freshest['position']}. Hunting."
    elif mem.last_known_enemy_area:
        thoughts = f"Turn {mem.turn}: CONVERGING on last known area {mem.last_known_enemy_area}. {len(mem.explored)} cells explored."
    else:
        thoughts = f"Turn {mem.turn}: SCOUTING. {len(mem.explored)} cells explored. {len(mem.known_hazards)} hazards known."

    return {"moves": moves, "thoughts": thoughts}


@app.post("/game_end")
async def game_end(payload: dict[str, Any]) -> dict[str, str]:
    """Called when the game ends. Clean up memory for this game."""
    game_id = payload.get("game_id")
    if game_id and game_id in games:
        del games[game_id]
    return {"status": "ok"}
