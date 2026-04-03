"""Scan and signature detection using Euclidean distance.

A cube detects an enemy if:
    distance(own_cube, enemy_cube) <= max(own_scan_radius, enemy_signature_radius)

Scan radius = ship size of the scanning cube.
Signature radius = ship size of the target cube.
"""

from __future__ import annotations

import math
from typing import Dict, List, Set, Tuple

Pos = Tuple[int, int, int]


def detect_enemies(
    own_cubes: Set[Pos],
    own_ship_sizes: Dict[Pos, int],
    enemy_cubes: Set[Pos],
    enemy_ship_sizes: Dict[Pos, int],
) -> List[Pos]:
    """Return list of enemy positions detected by any of own cubes."""
    detected: Set[Pos] = set()

    for enemy_pos in enemy_cubes:
        enemy_sig = enemy_ship_sizes.get(enemy_pos, 1)
        for own_pos in own_cubes:
            own_scan = own_ship_sizes.get(own_pos, 1)
            dist = math.sqrt(sum((own_pos[i] - enemy_pos[i]) ** 2 for i in range(3)))
            if dist <= max(own_scan, enemy_sig):
                detected.add(enemy_pos)
                break  # No need to check more own cubes for this enemy

    return list(detected)


def detect_hazards(
    own_cubes: Set[Pos],
    own_ship_sizes: Dict[Pos, int],
    hazards: Set[Pos],
) -> List[Pos]:
    """Return list of hazard positions within scan range of any own cube."""
    detected: Set[Pos] = set()

    for hazard_pos in hazards:
        for own_pos in own_cubes:
            own_scan = own_ship_sizes.get(own_pos, 1)
            dist = math.sqrt(sum((own_pos[i] - hazard_pos[i]) ** 2 for i in range(3)))
            if dist <= own_scan:
                detected.add(hazard_pos)
                break

    return list(detected)
