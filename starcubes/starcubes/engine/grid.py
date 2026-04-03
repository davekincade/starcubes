"""3D grid management: bounds checking, hazard placement, resource spawning."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Set, Tuple

Pos = Tuple[int, int, int]


def euclidean_distance(a: Pos, b: Pos) -> float:
    """Euclidean distance between two grid positions."""
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


@dataclass
class Grid:
    """Manages the 3D integer grid, hazards, and resources."""

    size: Tuple[int, int, int] = (32, 32, 32)
    hazards: Set[Pos] = field(default_factory=set)
    resources: Set[Pos] = field(default_factory=set)
    resource_spawn_interval: int = 10
    num_hazards: int = 50
    wakes: dict = field(default_factory=dict)  # pos -> list of {"player": int, "deposited_turn": int}

    def deposit_wake(self, pos: Pos, player: int, turn: int) -> None:
        """Add a wake marker at position."""
        self.wakes.setdefault(pos, []).append({"player": player, "deposited_turn": turn})

    def get_visible_wakes(self, pos: Pos, scan_radius: int, current_turn: int, max_age: int = 3, exclude_player: int | None = None) -> list[dict]:
        """Return wakes within scan_radius of pos that are at most max_age turns old."""
        results = []
        for wake_pos, markers in self.wakes.items():
            if euclidean_distance(pos, wake_pos) > scan_radius:
                continue
            for m in markers:
                age = current_turn - m["deposited_turn"]
                if 0 <= age <= max_age and m["player"] != exclude_player:
                    results.append({"position": list(wake_pos), "age": age, "player": m["player"]})
        return results

    def cleanup_wakes(self, current_turn: int, max_age: int = 3) -> None:
        """Remove wakes older than max_age turns."""
        to_delete = []
        for pos, markers in self.wakes.items():
            self.wakes[pos] = [m for m in markers if current_turn - m["deposited_turn"] <= max_age]
            if not self.wakes[pos]:
                to_delete.append(pos)
        for pos in to_delete:
            del self.wakes[pos]

    def in_bounds(self, pos: Pos) -> bool:
        """Check if position is within grid boundaries (0 to size-1 inclusive)."""
        return all(0 <= pos[i] < self.size[i] for i in range(3))

    def is_passable(self, pos: Pos) -> bool:
        """Check if position is in bounds and not a hazard."""
        return self.in_bounds(pos) and pos not in self.hazards

    def place_hazards(self, exclude: Set[Pos] | None = None) -> None:
        """Randomly place hazards, avoiding excluded positions."""
        exclude = exclude or set()
        self.hazards.clear()
        attempts = 0
        while len(self.hazards) < self.num_hazards and attempts < self.num_hazards * 10:
            pos = (
                random.randint(0, self.size[0] - 1),
                random.randint(0, self.size[1] - 1),
                random.randint(0, self.size[2] - 1),
            )
            if pos not in exclude and pos not in self.hazards:
                self.hazards.add(pos)
            attempts += 1

    def spawn_resources(self, turn: int, occupied: Set[Pos]) -> list[Pos]:
        """Spawn 1-3 resources near hazards every spawn interval. Returns newly spawned positions."""
        if turn == 0 or turn % self.resource_spawn_interval != 0:
            return []

        new_resources: list[Pos] = []
        count = random.randint(1, 3)
        hazard_list = list(self.hazards)
        if not hazard_list:
            return []

        attempts = 0
        while len(new_resources) < count and attempts < count * 20:
            hazard = random.choice(hazard_list)
            # Pick a random neighbor of the hazard
            dx, dy, dz = random.choice([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)])
            pos = (hazard[0] + dx, hazard[1] + dy, hazard[2] + dz)
            if self.in_bounds(pos) and pos not in self.hazards and pos not in occupied and pos not in self.resources:
                self.resources.add(pos)
                new_resources.append(pos)
            attempts += 1

        return new_resources

    @staticmethod
    def adjacent_positions(pos: Pos) -> list[Pos]:
        """Return the 6 face-adjacent positions."""
        x, y, z = pos
        return [
            (x + 1, y, z), (x - 1, y, z),
            (x, y + 1, z), (x, y - 1, z),
            (x, y, z + 1), (x, y, z - 1),
        ]

    @staticmethod
    def euclidean_distance(a: Pos, b: Pos) -> float:
        """Euclidean distance between two grid positions."""
        return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))

    def visible_resources(self, cube_pos: Pos) -> list[Pos]:
        """Return resources visible from cube_pos (Euclidean distance ≤ 1.5)."""
        return [r for r in self.resources if self.euclidean_distance(cube_pos, r) <= 1.5]
