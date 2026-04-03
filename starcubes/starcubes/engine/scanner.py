"""Scan and signature detection using Euclidean distance.

A cube detects an enemy if:
    distance(own_cube, enemy_cube) <= max(own_scan_radius, enemy_signature_radius)

Scan radius = floor(sqrt(ship_size) * 2)  — sublinear, diminishing returns on vision.
Signature radius = ship_size              — linear, you're still a big target.
"""

from __future__ import annotations

import math
from typing import Dict, List, Set, Tuple

Pos = Tuple[int, int, int]


def scan_radius(ship_size: int) -> int:
    """Compute scan radius from ship size.

    Sublinear: floor(sqrt(ship_size) * 2), minimum 1.
    Examples:
        size 1  → 2
        size 4  → 4
        size 9  → 6
        size 16 → 8
        size 25 → 10
    """
    return max(1, int(math.sqrt(ship_size) * 2))


def detect_enemies(
    own_cubes: Set[Pos],
    own_scan_radii: Dict[Pos, int],
    enemy_cubes: Set[Pos],
    enemy_signature_radii: Dict[Pos, int],
) -> List[Pos]:
    """Return list of enemy positions detected by any of own cubes.

    Detection rule: distance <= max(own_scan_radius, enemy_signature_radius)
    own_scan_radii: sublinear (use scan_radius() to compute from ship size)
    enemy_signature_radii: raw ship sizes (linear)
    """
    detected: Set[Pos] = set()

    for enemy_pos in enemy_cubes:
        enemy_sig = enemy_signature_radii.get(enemy_pos, 1)
        for own_pos in own_cubes:
            own_scan = own_scan_radii.get(own_pos, 1)
            dist = math.sqrt(sum((own_pos[i] - enemy_pos[i]) ** 2 for i in range(3)))
            if dist <= max(own_scan, enemy_sig):
                detected.add(enemy_pos)
                break  # No need to check more own cubes for this enemy

    return list(detected)


def detect_hazards(
    own_cubes: Set[Pos],
    own_scan_radii: Dict[Pos, int],
    hazards: Set[Pos],
) -> List[Pos]:
    """Return list of hazard positions within scan range of any own cube."""
    detected: Set[Pos] = set()

    for hazard_pos in hazards:
        for own_pos in own_cubes:
            own_scan = own_scan_radii.get(own_pos, 1)
            dist = math.sqrt(sum((own_pos[i] - hazard_pos[i]) ** 2 for i in range(3)))
            if dist <= own_scan:
                detected.add(hazard_pos)
                break

    return list(detected)
