"""Unit tests for v0.3 mechanics: asymmetric combat, movement penalty, sublinear scan."""

from __future__ import annotations

import math
import pytest
from starcubes.engine.game import (
    Cube, GameState, MoveResult, create_game, resolve_turn, build_turn_payload
)
from starcubes.engine.grid import Grid
from starcubes.engine.scanner import scan_radius
from starcubes.engine.ships import compute_ship_sizes


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def make_state_with_two_cubes(
    p0_pos=(5, 5, 5), p1_pos=(10, 10, 10),
    p0_size=1, p1_size=1,
) -> tuple[GameState, str, str]:
    """Create a minimal GameState with one cube per player, optionally part of larger ships."""
    state = GameState(grid=Grid(size=(32, 32, 32), num_hazards=0))
    state.starting_cube_count = 20

    # Spawn enough cubes to create the desired ship sizes.
    # Player 0: cluster starting at p0_pos
    for i in range(p0_size):
        pos = (p0_pos[0] + i, p0_pos[1], p0_pos[2])
        cid = f"p0_c{i}"
        state.cubes[cid] = Cube(cube_id=cid, position=pos, player=0)

    # Player 1: cluster starting at p1_pos
    for i in range(p1_size):
        pos = (p1_pos[0] + i, p1_pos[1], p1_pos[2])
        cid = f"p1_c{i}"
        state.cubes[cid] = Cube(cube_id=cid, position=pos, player=1)

    p0_leader = "p0_c0"
    p1_leader = "p1_c0"
    return state, p0_leader, p1_leader


# ─────────────────────────────────────────────────────────────────────────────
# Test 1: Asymmetric combat — large ship beats small ship
# ─────────────────────────────────────────────────────────────────────────────

def test_asymmetric_combat_large_beats_small():
    """Cube from ship of size 5 vs cube from ship of size 1 — small dies, large survives."""
    state, p0_id, p1_id = make_state_with_two_cubes(
        p0_pos=(5, 5, 5), p1_pos=(10, 5, 5),
        p0_size=5, p1_size=1,
    )

    # Move both cubes to the same cell (6,5,5)
    # p0_c0 is at (5,5,5), move +x → (6,5,5)
    # p1_c0 is at (10,5,5), move -x → (9,5,5)... need them to meet
    # Let's place them 1 apart and have each move toward the other.
    # Reset to simpler setup:
    state = GameState(grid=Grid(size=(32, 32, 32), num_hazards=0))
    state.starting_cube_count = 20

    # p0 ship of size 5 starting at (2,5,5)
    for i in range(5):
        cid = f"p0_c{i}"
        state.cubes[cid] = Cube(cube_id=cid, position=(2 + i, 5, 5), player=0)

    # p1 lone cube at (8,5,5)
    state.cubes["p1_c0"] = Cube(cube_id="p1_c0", position=(8, 5, 5), player=1)

    # Move p0_c0 (at (2,5,5)) and p1_c0 (at (8,5,5)) to converge at (7,5,5)
    # Actually easiest: place them 1 apart and meet head-on
    # Reset again with cube at (6,5,5) and (8,5,5), move toward (7,5,5)
    state = GameState(grid=Grid(size=(32, 32, 32), num_hazards=0))
    state.starting_cube_count = 20

    # p0 ship: 5 cubes from (1,5,5) to (5,5,5). Leader at (5,5,5).
    for i in range(5):
        cid = f"p0_c{i}"
        state.cubes[cid] = Cube(cube_id=cid, position=(1 + i, 5, 5), player=0)

    # p1 lone cube at (7,5,5)
    state.cubes["p1_c0"] = Cube(cube_id="p1_c0", position=(7, 5, 5), player=1)

    # p0 leader (p0_c4 at 5,5,5) moves +x to (6,5,5)
    # p1_c0 at (7,5,5) moves -x to (6,5,5)
    p0_moves = {"p0_c4": "+x"}
    p1_moves = {"p1_c0": "-x"}

    events = resolve_turn(state, p0_moves, p1_moves)

    # p1 (size 1) should be dead, p0_c4 (size 5) should be alive
    assert not state.cubes["p1_c0"].alive, "Small ship cube should be destroyed"
    assert state.cubes["p0_c4"].alive, "Large ship cube should survive"

    # Check events: combat_win for p0_c4, cube_destroyed for p1_c0
    event_types = [(e.type, e.cube_id, e.player) for e in events]
    assert any(e[0] == "combat_win" and e[1] == "p0_c4" and e[2] == 0 for e in event_types), \
        f"Expected combat_win for p0_c4, got: {event_types}"
    assert any(e[0] == "cube_destroyed" and e[1] == "p1_c0" and e[2] == 1 for e in event_types), \
        f"Expected cube_destroyed for p1_c0, got: {event_types}"


# ─────────────────────────────────────────────────────────────────────────────
# Test 2: Equal ship sizes — mutual destruction (unchanged behavior)
# ─────────────────────────────────────────────────────────────────────────────

def test_equal_ship_combat_mutual_destruction():
    """Equal ship sizes → both cubes destroyed."""
    state = GameState(grid=Grid(size=(32, 32, 32), num_hazards=0))
    state.starting_cube_count = 20

    # p0: ship of size 3 at (1,5,5)-(3,5,5)
    for i in range(3):
        cid = f"p0_c{i}"
        state.cubes[cid] = Cube(cube_id=cid, position=(1 + i, 5, 5), player=0)

    # p1: ship of size 3 at (5,5,5)-(7,5,5)
    for i in range(3):
        cid = f"p1_c{i}"
        state.cubes[cid] = Cube(cube_id=cid, position=(5 + i, 5, 5), player=1)

    # p0_c2 at (3,5,5) moves +x to (4,5,5)
    # p1_c0 at (5,5,5) moves -x to (4,5,5)
    p0_moves = {"p0_c2": "+x"}
    p1_moves = {"p1_c0": "-x"}

    events = resolve_turn(state, p0_moves, p1_moves)

    assert not state.cubes["p0_c2"].alive, "p0 cube should be destroyed (equal sizes)"
    assert not state.cubes["p1_c0"].alive, "p1 cube should be destroyed (equal sizes)"

    # No combat_win events — both lose
    combat_wins = [e for e in events if e.type == "combat_win"]
    assert len(combat_wins) == 0, f"No combat_win expected for equal ships, got: {combat_wins}"


# ─────────────────────────────────────────────────────────────────────────────
# Test 3: Movement credits — size-10 ship can only move every other turn
# ─────────────────────────────────────────────────────────────────────────────

def test_movement_credits_size10_every_other_turn():
    """Size-10 ship gets 0.5 credits/turn, so moves every other turn.

    We start the leader at 0 credits to directly observe the slowed→moved cycle
    without worrying about ship topology changing mid-test.
    The ship is a 10-cube 2D L-shape so it doesn't break apart during hold turns.
    """
    state = GameState(grid=Grid(size=(32, 32, 32), num_hazards=0))
    state.starting_cube_count = 20

    # Build a 10-cube ship as a 2-row block:
    # Row A: (1-5, 5, 5)
    # Row B: (1-5, 6, 5)
    # These 10 cubes are face-connected; the leader (p0_c0 at (1,5,5)) can hold
    # without breaking the ship.
    positions = (
        [(1 + i, 5, 5) for i in range(5)] +
        [(1 + i, 6, 5) for i in range(5)]
    )
    for i, pos in enumerate(positions):
        cid = f"p0_c{i}"
        state.cubes[cid] = Cube(cube_id=cid, position=pos, player=0, move_credits=0.0)

    # Player 1: just a distant cube to avoid win condition
    state.cubes["p1_c0"] = Cube(cube_id="p1_c0", position=(28, 28, 28), player=1)

    # Strategy: move ALL 10 cubes together to keep the ship intact across turns.
    # With move_credits=0.0 initially:
    #   Turn 1: add 0.5 → 0.5 → SLOWED (credits < 1.0); all cubes hold
    #   Turn 2: add 0.5 → 1.0; all cubes move +z together; credits → 0.0
    #   Turn 3: add 0.5 → 0.5 → SLOWED again
    leader = "p0_c0"
    all_p0_moves = {f"p0_c{i}": "+z" for i in range(10)}

    # Turn 1: should be slowed (0 + 0.5 = 0.5 < 1.0)
    events = resolve_turn(state, all_p0_moves, {})
    cube = state.cubes[leader]
    assert cube.last_move_result == MoveResult.SLOWED, f"Turn 1: should be slowed, got {cube.last_move_result}"
    assert abs(cube.move_credits - 0.5) < 0.001, f"Credits after turn 1 should be ~0.5, got {cube.move_credits}"

    # Turn 2: credits=0.5, add 0.5 → 1.0, all cubes move +z together (stay in 10-cube ship)
    events = resolve_turn(state, all_p0_moves, {})
    cube = state.cubes[leader]
    assert cube.last_move_result == MoveResult.MOVED, f"Turn 2: should move, got {cube.last_move_result}"
    assert abs(cube.move_credits) < 0.001, f"Credits after turn 2 should be ~0, got {cube.move_credits}"

    # Turn 3: credits=0.0, add 0.5 → 0.5, slowed again
    events = resolve_turn(state, all_p0_moves, {})
    cube = state.cubes[leader]
    assert cube.last_move_result == MoveResult.SLOWED, f"Turn 3: should be slowed again, got {cube.last_move_result}"


# ─────────────────────────────────────────────────────────────────────────────
# Test 4: Movement credits — size-5 cube always moves (1.0 credits/turn)
# ─────────────────────────────────────────────────────────────────────────────

def test_movement_credits_size5_always_moves():
    """Size ≤ 5 ships get 1.0 credits/turn so they can always move."""
    state = GameState(grid=Grid(size=(32, 32, 32), num_hazards=0))
    state.starting_cube_count = 20

    # Build a 5-cube ship for player 0
    for i in range(5):
        cid = f"p0_c{i}"
        state.cubes[cid] = Cube(cube_id=cid, position=(1 + i, 5, 5), player=0, move_credits=0.0)

    # Player 1: just a distant cube
    state.cubes["p1_c0"] = Cube(cube_id="p1_c0", position=(28, 28, 28), player=1)

    leader = "p0_c0"

    # Even starting with 0 credits, first turn adds min(1.0, 5/5)=1.0 → can move
    for turn_num in range(1, 6):
        events = resolve_turn(state, {leader: "+y"}, {})
        cube = state.cubes[leader]
        assert cube.last_move_result == MoveResult.MOVED, \
            f"Turn {turn_num}: size-5 cube should always move, got {cube.last_move_result}"


# ─────────────────────────────────────────────────────────────────────────────
# Test 5: Scan radius formula — sqrt-based sublinear
# ─────────────────────────────────────────────────────────────────────────────

def test_scan_radius_formula():
    """Verify scan_radius = floor(sqrt(ship_size) * 2), minimum 1."""
    cases = [
        (1, 2),   # floor(1.0 * 2) = 2
        (2, 2),   # floor(1.41 * 2) = 2
        (3, 3),   # floor(1.73 * 2) = 3
        (4, 4),   # floor(2.0 * 2) = 4
        (5, 4),   # floor(2.23 * 2) = 4
        (9, 6),   # floor(3.0 * 2) = 6
        (16, 8),  # floor(4.0 * 2) = 8
        (25, 10), # floor(5.0 * 2) = 10
    ]
    for ship_size, expected in cases:
        result = scan_radius(ship_size)
        assert result == expected, f"scan_radius({ship_size}) = {result}, expected {expected}"


# ─────────────────────────────────────────────────────────────────────────────
# Test 6: Signature radius is still linear (raw ship_size)
# ─────────────────────────────────────────────────────────────────────────────

def test_signature_radius_is_linear():
    """Signature radius = raw ship size (unchanged)."""
    # detect_enemies uses enemy_ship_sizes as-is for signature
    from starcubes.engine.scanner import detect_enemies

    # Big enemy ship (size 20) at (20,0,0)
    # Tiny own cube (size 1, scan_radius 2) at (0,0,0)
    # Distance = 20, enemy_sig = 20 → should detect (20 ≤ max(2, 20) = 20)
    own_pos = {(0, 0, 0)}
    own_scan_radii = {(0, 0, 0): scan_radius(1)}  # = 2
    enemy_pos = {(20, 0, 0)}
    enemy_sig_radii = {(20, 0, 0): 20}  # linear ship size

    detected = detect_enemies(own_pos, own_scan_radii, enemy_pos, enemy_sig_radii)
    assert (20, 0, 0) in detected, "Large enemy should be detectable via its signature radius"

    # Now put enemy just out of range (21 > 20)
    enemy_pos2 = {(21, 0, 0)}
    enemy_sig_radii2 = {(21, 0, 0): 20}
    detected2 = detect_enemies(own_pos, own_scan_radii, enemy_pos2, enemy_sig_radii2)
    assert (21, 0, 0) not in detected2, "Enemy just out of signature range should NOT be detected"


# ─────────────────────────────────────────────────────────────────────────────
# Test 7: build_turn_payload includes scan_radius field
# ─────────────────────────────────────────────────────────────────────────────

def test_payload_includes_scan_radius():
    """Per-cube data in /turn payload includes scan_radius field."""
    state = create_game(seed=42)
    # Run one turn with no moves so cubes stay put
    resolve_turn(state, {}, {})
    payload = build_turn_payload(state, 0)
    for cube_data in payload["your_cubes"]:
        assert "scan_radius" in cube_data, f"scan_radius missing from cube {cube_data.get('cube_id')}"
        assert "ship_size" in cube_data, f"ship_size missing from cube {cube_data.get('cube_id')}"
        # scan_radius should equal scan_radius(ship_size)
        expected = scan_radius(cube_data["ship_size"])
        assert cube_data["scan_radius"] == expected, \
            f"scan_radius mismatch: got {cube_data['scan_radius']}, expected {expected}"


# ─────────────────────────────────────────────────────────────────────────────
# Test 8: combat_win appears in turn payload events
# ─────────────────────────────────────────────────────────────────────────────

def test_combat_win_in_payload():
    """combat_win events appear in the winning player's turn payload."""
    state = GameState(grid=Grid(size=(32, 32, 32), num_hazards=0))
    state.starting_cube_count = 20

    # p0: ship of 5, leader at (5,5,5)
    for i in range(5):
        cid = f"p0_c{i}"
        state.cubes[cid] = Cube(cube_id=cid, position=(1 + i, 5, 5), player=0)

    # p1: lone cube at (7,5,5)
    state.cubes["p1_c0"] = Cube(cube_id="p1_c0", position=(7, 5, 5), player=1)

    p0_moves = {"p0_c4": "+x"}  # (5,5,5) → (6,5,5)
    p1_moves = {"p1_c0": "-x"}  # (7,5,5) → (6,5,5)

    resolve_turn(state, p0_moves, p1_moves)

    # Build payload for winner (player 0)
    payload = build_turn_payload(state, 0)
    event_types = [e["type"] for e in payload["events"]]
    assert "combat_win" in event_types, f"combat_win should be in p0 payload, got: {event_types}"

    # Build payload for loser (player 1) — should see enemy_destroyed, not combat_win
    payload1 = build_turn_payload(state, 1)
    p1_event_types = [e["type"] for e in payload1["events"]]
    assert "combat_win" not in p1_event_types, "combat_win should NOT appear in loser's payload"
    assert "cube_destroyed" in p1_event_types, "loser should see cube_destroyed for their own cube"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
