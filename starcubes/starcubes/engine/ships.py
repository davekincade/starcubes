"""Connected component detection for ships using BFS flood fill on face-adjacency."""

from __future__ import annotations

from collections import deque
from typing import Dict, List, Set, Tuple

Pos = Tuple[int, int, int]


def find_ships(cube_positions: Set[Pos]) -> List[Set[Pos]]:
    """Find all connected components (ships) among cube positions using 6-connected BFS.

    Returns a list of sets, each set being the positions of one ship.
    """
    visited: Set[Pos] = set()
    ships: List[Set[Pos]] = []

    for pos in cube_positions:
        if pos in visited:
            continue
        # BFS from this position
        ship: Set[Pos] = set()
        queue = deque([pos])
        visited.add(pos)
        while queue:
            current = queue.popleft()
            ship.add(current)
            x, y, z = current
            for neighbor in [
                (x + 1, y, z), (x - 1, y, z),
                (x, y + 1, z), (x, y - 1, z),
                (x, y, z + 1), (x, y, z - 1),
            ]:
                if neighbor in cube_positions and neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        ships.append(ship)

    return ships


def compute_ship_sizes(cube_positions: Set[Pos]) -> Dict[Pos, int]:
    """Return a dict mapping each cube position to its ship size."""
    ships = find_ships(cube_positions)
    sizes: Dict[Pos, int] = {}
    for ship in ships:
        size = len(ship)
        for pos in ship:
            sizes[pos] = size
    return sizes
