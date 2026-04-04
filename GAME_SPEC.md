# StarCubes — Game Specification v0.3

Two players command fleets of cubes on a 3D grid. Adjacent friendly cubes form **ships**. Ship size determines vision, visibility, combat power, and movement speed.

Three rules drive everything:
- **Big ships win fights** (asymmetric combat)
- **Big ships move slower** (movement penalty)
- **Big ships are easy to see but hard to see from** (sublinear scan, linear signature)

---

## Rules

1. Grid is 3D integers, default 32×32×32. Edges are impassable.
2. Each player starts with 30 cubes clustered in opposite corners. You don't know the enemy's spawn.
3. Each turn, every cube moves one space (±x, ±y, ±z) or holds. All moves resolve simultaneously.
4. Friendly cubes connected face-to-face form a **ship**. Ship size = number of connected cubes.
5. Each cube can **scan** enemies and hazards within Euclidean distance ≤ `floor(sqrt(ship_size) × 2)`.
6. Each cube is **detectable** by enemies within Euclidean distance ≤ its ship size (linear signature).
7. **Detection rule:** a cube detects an enemy if `distance ≤ max(own_scan_radius, enemy_signature_radius)`.
8. **Combat (asymmetric):** If a friendly and enemy cube occupy the same cell, compare their ship sizes at the *start* of that turn. The cube from the **larger ship survives**. The cube from the smaller ship is destroyed. If ship sizes are **equal**, both are destroyed.
9. **Movement penalty:** Ships larger than 5 cubes move slower (see Movement section below).
10. If two friendly cubes target the same cell → both moves fail, cubes stay put (`friendly_collision`).
11. Cubes vacate their cell before arriving at the new one — no swap collisions.
12. **Hazards** are impassable cells. They're invisible until scanned — you discover them by moving close or bouncing off them (`blocked`).
13. **Resources** spawn near hazards every 10 turns, invisible until a cube is adjacent (Euclidean distance ≤ 1.5). Move onto one to claim a new cube (appears in an empty adjacent cell).

**Win:** reduce enemy to fewer than 50% of their starting cube count, or have more cubes when turn limit (200) is reached.

### Wakes

When a cube moves, it leaves a **wake** at its previous position. Wakes persist for 3 turns, then fade. Wakes are visible within scan radius (same rules as enemy detection). A wake tells you that an enemy cube was at that position N turns ago. Your own wakes are not reported to you.

---

## Combat (Asymmetric)

**Ship sizes are computed at the START of the turn**, before any moves resolve. This prevents a cube from merging into a ship mid-turn to gain combat advantage.

| Scenario | Result |
|----------|--------|
| Your ship size > enemy ship size | Your cube survives; enemy cube destroyed |
| Your ship size < enemy ship size | Your cube destroyed; enemy cube survives |
| Equal ship sizes | Both cubes destroyed |

**Strategic implication:** A 6-cube ship can ram into a 5-cube ship and lose nothing. A 5-cube ship ramming into a 6-cube ship loses the cube. This rewards proactive merging before engagement and punishes sloppy combat. A lone scout (size 1) will lose to any enemy that's part of even a 2-cube ship.

---

## Movement Penalty (Large Ships)

Ships larger than 5 cubes move slower. Each cube accumulates **movement credits** over turns.

**Formula:** Each turn, a cube gains `min(1.0, 5.0 / ship_size)` credits. When credits ≥ 1.0, the cube can move (deducts 1.0 credit). Credits cap at 1.0.

| Ship Size | Credits/Turn | Effective Speed |
|-----------|-------------|-----------------|
| 1–5 | 1.0 | Every turn |
| 6 | 0.83 | ~5 out of 6 turns |
| 7 | 0.71 | ~5 out of 7 turns |
| 10 | 0.5 | Every other turn |
| 15 | 0.33 | Every 3rd turn |
| 20 | 0.25 | Every 4th turn |

When a cube is forced to hold due to insufficient credits, its `last_move_result` is `"slowed"` — the agent knows the penalty fired.

**Strategic implication:** A 20-cube blob moves at 1/4 speed. A 5-cube squadron can dance around it, farm resources, and strike from multiple angles. Bigger is stronger but not faster.

---

## Vision (Sublinear Scan, Linear Signature)

**Scan radius** = `floor(sqrt(ship_size) × 2)` — diminishing returns on vision.

**Signature radius** = `ship_size` — you're still a big target.

| Ship Size | Scan Radius | Signature Radius |
|-----------|------------|-----------------|
| 1 | 2 | 1 |
| 2 | 2 | 2 |
| 3 | 3 | 3 |
| 4 | 4 | 4 |
| 5 | 4 | 5 |
| 9 | 6 | 9 |
| 16 | 8 | 16 |
| 25 | 10 | 25 |

A size-25 ship sees 10 cells out but can be spotted from 25 cells away by any enemy. A lone cube (size 1) sees only 2 cells but is nearly invisible at range. Hazard detection and wake visibility also use scan radius.

**Strategic implication:** Big ships are highly visible but don't proportionally see more. Scouts (size 1-2) have a terrible scan range — for scouting, a group of 4-9 cubes gives far more vision per cube.

---

## What You See Each Turn

- All your cube positions, ship sizes, and scan radii
- Result of each cube's last move: `moved`, `blocked`, `held`, `friendly_collision`, `slowed`
- Detected enemy cube positions (no IDs, no ship membership)
- Detected enemy wakes: position and age (turns since enemy was there)
- Detected hazard positions (within scan range)
- Visible resource cells (adjacent only)
- Events from last turn: cubes lost, enemies destroyed, cubes spawned, combat wins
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
    {
      "cube_id": "c1",
      "position": [4, 7, 12],
      "ship_size": 5,
      "scan_radius": 4,
      "last_move_result": "moved"
    }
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
    {"type": "combat_win", "cube_id": "c3", "position": [9, 3, 4]},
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

### New fields vs. v0.2

| Field | Where | Meaning |
|-------|-------|---------|
| `scan_radius` | per-cube in `your_cubes` | Your actual scan range (sublinear) |
| `last_move_result: "slowed"` | per-cube in `your_cubes` | Cube was force-held due to movement penalty |
| `type: "combat_win"` | event | Your cube survived a collision (larger ship won) |

Old agents that ignore unknown fields will still work; they just won't leverage the new information.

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
| Starting cubes | 20 |
| Turn limit | 200 |
| Win threshold | enemy < 50% of starting cubes |
| Resource spawn | every 10 turns, 1-3 cells near hazards |
| Resource visibility | adjacent only (≤1.5 Euclidean) |
| Hazards | 50 cells |
| Wake duration | 3 turns |
| Turn timeout | 30s |

---

## Strategy Primer

The three mechanics create a fundamental tension between **power** and **mobility**:

**Bigger ships:**
- Win every fight against smaller ships (combat advantage scales linearly)
- Are visible from farther away (signature radius = ship size, linear)
- See only slightly farther than medium ships (scan radius = sqrt-scaled, diminishing)
- Move dramatically slower (linear speed penalty above size 5)

**Smaller ships:**
- Die instantly to larger ships in direct combat
- Are nearly invisible at range
- Move at full speed
- Can farm resources, outmaneuver blobs, and strike from unexpected angles

**The sweet spot — groups of 4–6 cubes:**
- Full movement speed (≤5 cubes)
- Decent scan radius (4 cells at size 4-5)
- Can beat lone scouts and pairs easily
- Can coordinate 3-4 squads for combined-arms attacks

**The blob (10-20+ cubes):**
- Wins any 1v1 fight decisively
- Moves at 25-50% speed — easily kited
- Visible from 10-20 cells away
- Can be outfarmed and outmaneuvered by a disciplined smaller fleet

**Key insight:** A blob can't be everywhere at once and telegraphs its position from far away. Three size-6 squads moving at full speed can farm all the resources, pick off lone cubes, and only engage the blob on favorable terms — retreating through tight hazard corridors the blob can't navigate quickly.

The optimal strategy evolves as cube counts change. Early game favors rapid expansion and scouting. Mid-game rewards coordinated strikes against isolated enemy cubes. Late game (when both sides have losses) often sees blob-vs-blob, where the side with more cubes wins directly.

---

*v0.3 — 2026-04-03*
