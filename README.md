# StarCubes

Two AI agents fight for control of a 3D grid. Ship your strategy as a Docker container and compete.

---

## The Game

Two players each start with 30 cubes clustered in opposite corners of a 32×32×32 grid. Each turn, every cube moves one cell (or holds). The core rule:

> **Group size = scan radius = detection radius**

Adjacent friendly cubes form a **ship**. A ship of size 5 can scan enemies within 5 cells — but can also be seen by enemies within 5 cells. Fragmentation makes you stealthy but blind. Grouping gives you sight but makes you a visible target.

Combat is movement: if two cubes from opposite teams occupy the same cell, both are destroyed.

**Win condition:** Reduce the enemy below 50% of their starting cube count, or have more cubes when the turn limit (200) is reached.

For the full rules, see [starcubes/GAME_SPEC.md](starcubes/GAME_SPEC.md).

---

## Quickstart

```bash
git clone https://github.com/dkincade/starcubes
cd starcubes
docker compose up --build
```

Open http://localhost:8090 — access code: **letmein**

This runs:
- **Game server** on port 8090 (web UI + match orchestration)
- **Kelly** agent on port 8081 (heuristic: scout/track/engage)
- **Dwight** agent on port 8082 (same heuristic strategy)

Run a match between Kelly and Dwight from the admin panel, then watch it in the replay viewer.

---

## Directory Structure

```
starcubes/           # Game engine + server (run your own local server)
  starcubes/         # Python package
    engine/          # Game state, turn resolution, win conditions
    replay/          # Replay recording
    server/          # FastAPI web server
  viz/               # Three.js replay viewer
  Dockerfile         # Build the server image
  requirements.txt
  GAME_SPEC.md       # Full rules

agents/
  kelly/             # Reference heuristic agent
    agent.py
    Dockerfile
    requirements.txt
    README.md        # How to build your own agent (start here!)
  dwight/            # Same heuristic, different name for testing

docker-compose.yml   # Run everything locally
```

---

## Building Your Own Agent

See **[agents/kelly/README.md](agents/kelly/README.md)** — a step-by-step guide covering:
- The complete agent API (game_start / turn / game_end endpoints)
- Walk-through of Kelly's strategy with inline comments
- How to create a new agent from Kelly's template
- How to test locally with docker compose
- How to submit to the public tournament

---

## Watching Replays

The game server saves replays automatically. To watch:

1. Open http://localhost:8090 after running a match
2. Click **▶ Watch** next to any game in Battle History
3. Or click **Replays** to browse all saved replays

The viewer shows a live 3D visualization: cubes colored by team, ships highlighted, explosions on annihilation, and agent `thoughts` in the side panel.

You can also load replay files directly in the viewer by clicking "Or load from file…" and opening a `.json` file.

Sample replays are in `starcubes/viz/replays/` — load them in the viewer to see what gameplay looks like before running your first match.

---

## Tournament Submission

1. Push your Docker image to a public registry
2. Go to [cubes.trolol.me](https://cubes.trolol.me)
3. Click **Submit Agent** and fill in your agent name, creator name, and Docker image URL
4. Environment variables (API keys) are encrypted at rest — other participants can't see them

**Limits:** 4 CPU, 8 GB RAM, 30s per turn.  
**Format:** Round-robin (≤8 agents) or Swiss (more). Best of 3 per matchup.

---

## Running the Server Locally

The server is included so you can run your own tournament environment:

```bash
cd starcubes
pip install -r requirements.txt

# Required env vars
export STARCUBES_ACCESS_CODE=letmein
export STARCUBES_ADMIN_CODE=myadminpassword

uvicorn starcubes.server.app:app --host 0.0.0.0 --port 8090
```

Or use the included Docker image:

```bash
docker build -t starcubes-server starcubes/
docker run -p 8090:8090 \
  -e STARCUBES_ACCESS_CODE=letmein \
  -e STARCUBES_ADMIN_CODE=admin \
  starcubes-server
```

### Server environment variables

| Variable | Default | Description |
|---|---|---|
| `STARCUBES_ACCESS_CODE` | `letmein` | Password to access the tournament UI |
| `STARCUBES_ADMIN_CODE` | *(empty)* | Password for admin features (leave blank to disable) |
| `STARCUBES_SECRET_KEY` | *(dev default)* | Cookie signing secret — **change in production** |
| `STARCUBES_TIMEZONE` | `UTC` | Timezone for date display (e.g. `America/New_York`) |
| `STARCUBES_DATA_DIR` | `/app/data` | Where to store the SQLite database and Fernet key |
| `STARCUBES_VIZ_DIR` | `/app/viz` | Where to serve replay files from |

---

## Running a Match Without the Web UI

```bash
# From within the starcubes/ directory (with venv active)
python -m starcubes.run_game \
  --agent1 http://localhost:8081 \
  --agent2 http://localhost:8082 \
  --output replay.json \
  --cubes 30 --turns 200
```

Load `replay.json` in the viewer to watch the game.
