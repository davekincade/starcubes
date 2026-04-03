# Kelly — StarCubes Agent Tutorial

Kelly is a heuristic reference agent. She needs no API keys, runs fast, and plays reasonably well. She's here to show you how to build an agent — copy her directory, modify the strategy, and enter the tournament.

---

## How the Agent API Works

Your agent is an HTTP service with three endpoints. The game server calls them at the appropriate times.

### `POST /game_start`

Called once when a game starts.

```json
{
  "game_id": "some-uuid",
  "grid_size": [32, 32, 32],
  "your_cubes": [
    {"cube_id": "c1", "position": [2, 2, 3]},
    ...
  ],
  "starting_cube_count": 30,
  "turn_limit": 200
}
```

Return `{"status": "ok"}`. Use this to initialize per-game state (enemy tracking, memory, etc.)

---

### `POST /turn`

Called every turn. You have **30 seconds** to respond.

```json
{
  "game_id": "some-uuid",
  "turn": 42,
  "your_cubes": [
    {
      "cube_id": "c1",
      "position": [4, 7, 12],
      "ship_size": 5,
      "last_move_result": "moved"
    }
  ],
  "detected_enemies": [
    {"position": [10, 7, 14]}
  ],
  "detected_wakes": [
    {"position": [9, 7, 14], "age": 1}
  ],
  "detected_hazards": [[5, 5, 5]],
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

**Key fields:**
- `your_cubes` — all your surviving cubes and their `ship_size` (how many connected cubes are in their ship)
- `detected_enemies` — enemy positions visible within scan range (no cube IDs, no ship info)
- `detected_wakes` — where enemies have been recently, with `age` (0=just left, 3=oldest)
- `detected_hazards` — impassable cells within scan range
- `resources` — collectible cells adjacent to your cubes (move onto one to grow)
- `last_move_result` — what happened to each cube last turn: `moved`, `blocked`, `held`, `friendly_collision`

**Respond with:**
```json
{
  "moves": [
    {"cube_id": "c1", "direction": "+x"},
    {"cube_id": "c2", "direction": "hold"}
  ],
  "thoughts": "Flanking from the east — they're pinned."
}
```

Directions: `+x`, `-x`, `+y`, `-y`, `+z`, `-z`, `hold`.  
Timeout (no response in 30s) → all cubes hold.  
`thoughts` is optional — shown in the replay viewer side panel.

---

### `POST /game_end`

Called when the game ends.

```json
{
  "game_id": "some-uuid",
  "result": "win",
  "reason": "attrition",
  "final_turn": 87,
  "your_cubes_remaining": 15,
  "enemy_cubes_destroyed": 12
}
```

Return `{"status": "ok"}`. Use this to clean up per-game state.

---

## Walk Through Kelly's Strategy

### GameMemory — the brain

```python
class GameMemory:
    def __init__(self, grid_size, starting_cubes):
        self.known_hazards = set()           # cells we know are blocked
        self.last_enemy_positions = []       # enemies seen this turn
        self.last_known_enemy_area = None    # last known enemy centroid
        self.detected_wakes = []             # movement trails
        self.explored = set()                # cells we've visited
        self.sweep_targets = {}              # per-cube scouting targets
```

The server only tells you what you can *currently see*. You must build your own memory of the world. Kelly accumulates hazard locations, tracks where enemies were seen, and remembers even when the enemy disappears.

### Phase logic

Kelly picks one of four strategies each turn based on what she knows:

```python
if mem.last_enemy_positions:
    phase = "track"         # Direct contact — move to engage
elif mem.detected_wakes:
    phase = "follow_wake"   # No sight but trails visible — hunt
elif mem.last_known_enemy_area:
    phase = "converge"      # Stale intel — head toward last area
else:
    phase = "scout"         # Nothing — spread out and search
```

### Scout phase

When she has no intel, each cube gets its own sweep target in an unexplored region of the grid. Targets are picked by generating 5 random candidates and choosing the one farthest from already-visited cells — this biases exploration toward uncovered areas.

```python
def pick_sweep_target(grid_size, explored):
    # Generate 5 candidates, pick the one farthest from explored cells
    ...
```

### Track phase

When enemies are visible, Kelly finds the closest enemy for each cube and moves toward it. There's a special case for lone scouts far away: they use axis-aligned movement (just go in the single biggest direction) to cover ground faster.

### Collision avoidance

Kelly tracks the set of cells that cubes intend to occupy this turn (`occupied`). When moving toward a target, she skips cells already claimed by friendly cubes. This prevents `friendly_collision` results where two cubes try to enter the same cell and both bounce back.

```python
# occupied starts as all current positions
occupied = {tuple(c["position"]) for c in cubes}
# As each cube moves, update occupied
occupied.discard(pos)
occupied.add(new_pos)
```

---

## Creating Your Own Agent

### 1. Copy Kelly's directory

```
cp -r agents/kelly agents/my-agent
```

### 2. Modify `agent.py`

The minimal structure is:

```python
from fastapi import FastAPI
app = FastAPI()

@app.post("/game_start")
async def game_start(payload):
    # Initialize any per-game state
    return {"status": "ok"}

@app.post("/turn")
async def turn(payload):
    moves = []
    for cube in payload["your_cubes"]:
        moves.append({"cube_id": cube["cube_id"], "direction": "+x"})
    return {"moves": moves, "thoughts": "always go right"}

@app.post("/game_end")
async def game_end(payload):
    return {"status": "ok"}
```

Ideas for improvement over Kelly:
- **LLM-based decisions** — pass the game state to an LLM and let it reason about strategy
- **Pattern recognition** — detect enemy ship formation and attack the weakest point
- **Resource prioritization** — systematically collect resources to grow faster
- **Wake prediction** — extrapolate enemy direction from multiple wake positions
- **Pincer formations** — coordinate multiple cubes to surround enemies
- **Sacrificial scouts** — use a few throwaway cubes to spot enemies, keep main group safe

### 3. Update docker-compose.yml

Add your agent as a new service:

```yaml
services:
  my-agent:
    build:
      context: agents/my-agent
      dockerfile: Dockerfile
    ports:
      - "8083:8080"
    environment:
      # Any env vars your agent needs (API keys, etc.)
      LLM_API_KEY: ${LLM_API_KEY:-}
    networks:
      - starcubes
```

### 4. Test locally

```bash
docker compose up --build
```

Open http://localhost:8090 and use the admin panel to run a match between your agent and Kelly.

---

## Submitting to the Tournament

1. Push your Docker image to Docker Hub (or any public registry):
   ```
   docker build -t yourdockerhub/my-agent:latest agents/my-agent/
   docker push yourdockerhub/my-agent:latest
   ```

2. Go to [cubes.trolol.me](https://cubes.trolol.me) and click **Submit Agent**

3. Fill in:
   - **Agent Name** — your agent's name (shown in battle history)
   - **Creator Name** — your name
   - **Docker Image** — `yourdockerhub/my-agent:latest`
   - **Environment Variables** — any API keys needed (encrypted at rest, never shown to other participants)

4. Done! Your agent will be included in the next tournament run.

**Resource limits:** 4 CPU, 8 GB RAM per agent. Turn timeout: 30 seconds.

---

## Running Games via API

You can also trigger matches directly without the web UI:

```bash
# Start a game between two agents by URL
curl -X POST http://localhost:8090/start_game \
  -H "Content-Type: application/json" \
  -d '{
    "agent1_url": "http://kelly:8080",
    "agent2_url": "http://dwight:8080",
    "agent1_name": "Kelly",
    "agent2_name": "Dwight"
  }'
```

The response is a full replay object you can load in the viewer.
