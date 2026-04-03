"""Records full game state each turn as JSON for visualization replay."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from starcubes.engine.game import GameState, build_turn_payload


class ReplayRecorder:
    """Records game state each turn for replay visualization."""

    def __init__(self, game_id: str, grid_size: list[int], p0_name: str = "Player 0", p1_name: str = "Player 1"):
        self.game_id = game_id
        self.grid_size = grid_size
        self.frames: List[Dict[str, Any]] = []
        self.metadata: Dict[str, Any] = {
            "game_id": game_id,
            "grid_size": grid_size,
            "p0_name": p0_name,
            "p1_name": p1_name,
        }

    def record_turn(
        self,
        state: GameState,
        p0_thoughts: str = "",
        p1_thoughts: str = "",
    ) -> None:
        """Record the current game state as a replay frame."""
        p0_payload = build_turn_payload(state, 0)
        p1_payload = build_turn_payload(state, 1)

        p0_cubes = [
            {"cube_id": c.cube_id, "position": list(c.position), "alive": c.alive}
            for c in state.cubes.values() if c.player == 0
        ]
        p1_cubes = [
            {"cube_id": c.cube_id, "position": list(c.position), "alive": c.alive}
            for c in state.cubes.values() if c.player == 1
        ]

        # Collect all active wakes for visualization
        all_wakes = []
        for pos, markers in state.grid.wakes.items():
            for m in markers:
                age = state.turn - m["deposited_turn"]
                all_wakes.append({"position": list(pos), "player": m["player"], "age": age})

        frame: Dict[str, Any] = {
            "turn": state.turn,
            "p0_cubes": p0_cubes,
            "p1_cubes": p1_cubes,
            "wakes": all_wakes,
            "p0_detected_enemies": p0_payload["detected_enemies"],
            "p1_detected_enemies": p1_payload["detected_enemies"],
            "hazards": [list(h) for h in state.grid.hazards],
            "resources": [list(r) for r in state.grid.resources],
            "events": [
                {
                    "type": e.type,
                    "cube_id": e.cube_id,
                    "position": list(e.position) if e.position else None,
                    "player": e.player,
                }
                for e in state.events
            ],
            "score": {
                "p0_cubes": state.player_cube_count(0),
                "p1_cubes": state.player_cube_count(1),
                "p0_destroyed": state.cubes_destroyed[0],
                "p1_destroyed": state.cubes_destroyed[1],
            },
            "p0_thoughts": p0_thoughts,
            "p1_thoughts": p1_thoughts,
        }
        self.frames.append(frame)

    def record_end(self, state: GameState) -> None:
        """Record final game result."""
        self.metadata["final_turn"] = state.turn
        self.metadata["winner"] = state.winner
        self.metadata["win_reason"] = state.win_reason
        self.metadata["p0_final_cubes"] = state.player_cube_count(0)
        self.metadata["p1_final_cubes"] = state.player_cube_count(1)

    def save(self, path: str | Path) -> None:
        """Write replay to JSON file."""
        data = {
            "metadata": self.metadata,
            "frames": self.frames,
        }
        Path(path).write_text(json.dumps(data, indent=2))

    def to_dict(self) -> Dict[str, Any]:
        """Return replay as a dict."""
        return {
            "metadata": self.metadata,
            "frames": self.frames,
        }
