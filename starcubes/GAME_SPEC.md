# StarCubes — Game Specification v0.2

Two players command fleets of cubes on a 3D grid. Adjacent friendly cubes form **ships**. Ship size determines vision and visibility. Combat is movement.

One rule drives everything: **group size = scan radius = signature radius**.

---

## Rules

1. Grid is 3D integers, default 32×32×32. Edges are impassable.
2. Each player starts with 20 cubes clustered in opposite corners. You don't know the enemy's spawn.
3. Each turn, every cube moves one space (±x, ±y, ±z) or holds. All moves resolve simultaneously.
4. Friendly cubes connected face-to-face form a **ship**. Ship size = number of connected cubes.
5. Each cube can **scan** enemies and hazards within Euclidean distance ≤ its ship size.
6. Each cube is **detectable** by enemies within Euclidean distance ≤ its ship size.
7. If a friendly and enemy cube occupy the same cell → **both destroyed**.
8. If two friendly cubes target the same cell → both moves fail, cubes stay put.
9. Cubes vacate their cell before arriving at the new one — no swap collisions.
10. **Hazards** are impassable cells. They're invisible until scanned — you discover them by moving close or bouncing off them (`blocked`).
11. **Resources** spawn near hazards every 10 turns, invisible until a cube is adjacent (Euclidean distance ≤ 1.5). Move onto one to claim a new cube (appears in an empty adjacent cell).

**Win:** reduce enemy to fewer than 50% of their starting cube count, or have more cubes when turn limit (200) is reached.

### Wakes

When a cube moves, it leaves a **wake** at its previous position. Wakes persist for 3 turns, then fade. Wakes are visible within scan radius (same rules as enemy detection — Euclidean distance ≤ ship size). A wake tells you that an enemy cube was at that position N turns ago. Your own wakes are not reported to you.

Use wakes to track enemy movement: if you see a wake with age=1, the enemy was there last turn. Follow the trail direction to intercept them.

---

## What You See Each Turn

- All your cube positions and ship sizes
- Result of each cube's last move: `moved`, `blocked`, `held`, `friendly_collision`
- Detected enemy cube positions (no IDs, no ship membership)
- Detected enemy wakes: position and age (turns since enemy was there)
- Detected hazard positions (within scan range)
- Visible resource cells (adjacent only)
- Events from last turn: cubes lost, enemies destroyed, cubes spawned
- Your score (cubes remaining, enemies destroyed). Enemy total is hidden.

---

## Agent API

HTTP service on port 8080. Three endpoints:

### POST /game_start
```json
{
  "game_id": "uuid",
  "grid_size": [32, 32, 32],
  "your_cubes": [{"cube_id": "c1", "position": [2, 2, 3]}],
  "starting_cube_count": 20,
  "turn_limit": 200
}
```
Return `200 OK`.

### POST /turn
**Request:**
```json
{
  "game_id": "uuid",
  "turn": 42,
  "your_cubes": [
    {"cube_id": "c1", "position": [4, 7, 12], "ship_size": 5, "last_move_result": "moved"}
  ],
  "detected_enemies": [
    {"position": [10, 7, 14]}
  ],
  "detected_wakes": [
    {"position": [9, 7, 14], "age": 1}
  ],
  "detected_hazards": [[5, 5, 5], [6, 5, 5]],
  "resources": [[15, 20, 8]],
  "score": {
    "your_cubes_remaining": 18,
    "enemy_cubes_destroyed": 3,
    "your_cubes_lost": 2
  },
  "events": [
    {"type": "cube_destroyed", "cube_id": "c7", "position": [9, 3, 4]},
    {"type": "enemy_destroyed", "position": [9, 3, 4]},
    {"type": "cube_spawned", "cube_id": "c21", "position": [4, 6, 12]}
  ]
}
```

**Response (within 30 seconds):**
```json
{
  "moves": [
    {"cube_id": "c1", "direction": "+x"},
    {"cube_id": "c2", "direction": "hold"}
  ],
  "thoughts": "Flanking detected cluster from -z."
}
```

Directions: `+x`, `-x`, `+y`, `-y`, `+z`, `-z`, `hold`. Timeout → all cubes hold. `thoughts` is optional, displayed in visualization.

### POST /game_end
```json
{
  "game_id": "uuid",
  "result": "win",
  "reason": "attrition",
  "final_turn": 87,
  "your_cubes_remaining": 15,
  "enemy_cubes_destroyed": 12
}
```
Return `200 OK`.

---

## Submission

Ship a `docker-compose.yml`. Service exposes port 8080. Network access is allowed (call your LLMs, your supercomputers, your TaskRabbits). 30-second turn timeout. Resource limits: 4 CPU, 8GB RAM.

---

## Tournament

Best of 3 per matchup, different hazard layouts each game. Round-robin ≤8 entries, Swiss if more.

---

## Visualization

Engine writes a replay log (JSON per turn). Three.js viewer with:
- 3D grid, cubes colored by team, ships highlighted
- Explosions on annihilation, resource cell pulses
- Agent `thoughts` in side panel
- Playback controls + live WebSocket view

---

## Defaults

| Parameter | Value |
|-----------|-------|
| Grid | 32³ |
| Starting cubes | 30 |
| Turn limit | 200 |
| Win threshold | enemy < 50% of starting cubes |
| Resource spawn | every 10 turns, 1-3 cells near hazards |
| Resource visibility | adjacent only (≤1.5 Euclidean) |
| Hazards | 50 cells |
| Wake duration | 3 turns |
| Turn timeout | 30s |

---

*v0.2 — 2026-03-26*
