"""FastAPI server that orchestrates games between two agent HTTP services."""

from __future__ import annotations

import asyncio
import json
import os as _os
import sqlite3
import subprocess
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware

from starcubes.engine.game import (
    GameState,
    build_game_end_payload,
    build_game_start_payload,
    build_turn_payload,
    create_game,
    resolve_turn,
)
from starcubes.replay.recorder import ReplayRecorder

# ---------------------------------------------------------------------------
# App & config (all secrets via environment variables)
# ---------------------------------------------------------------------------

SECRET_KEY = _os.environ.get("STARCUBES_SECRET_KEY", "starcubes-change-this-in-production")
SALT = "session"
ACCESS_CODE = _os.environ.get("STARCUBES_ACCESS_CODE", "letmein")
ADMIN_CODE = _os.environ.get("STARCUBES_ADMIN_CODE", "")
COOKIE_MAX_AGE = 7 * 24 * 3600  # 7 days
TZ = ZoneInfo(_os.environ.get("STARCUBES_TIMEZONE", "UTC"))

_serializer = URLSafeTimedSerializer(SECRET_KEY)

_project_root = _os.path.dirname(_os.path.dirname(_os.path.dirname(__file__)))
_viz_dir = _os.environ.get("STARCUBES_VIZ_DIR", _os.path.join(_project_root, "viz"))
_data_dir = _os.environ.get("STARCUBES_DATA_DIR", _os.path.join(_project_root, "data"))
_os.makedirs(_data_dir, exist_ok=True)

DB_PATH = _os.path.join(_data_dir, "agents.db")
_ENV_KEY_PATH = _os.path.join(_data_dir, ".env_key")

# ---------------------------------------------------------------------------
# Fernet encryption for env vars
# ---------------------------------------------------------------------------

def _get_fernet():
    """Load or create Fernet key, return Fernet instance."""
    from cryptography.fernet import Fernet
    if _os.path.exists(_ENV_KEY_PATH):
        with open(_ENV_KEY_PATH, "rb") as f:
            key = f.read().strip()
    else:
        key = Fernet.generate_key()
        with open(_ENV_KEY_PATH, "wb") as f:
            f.write(key)
        _os.chmod(_ENV_KEY_PATH, 0o600)
    return Fernet(key)


def _encrypt_env_vars(env_text: str) -> str:
    """Encrypt env vars string (key=value lines) to base64 ciphertext."""
    if not env_text.strip():
        return ""
    fernet = _get_fernet()
    return fernet.encrypt(env_text.encode()).decode()


def _decrypt_env_vars(ciphertext: str) -> str:
    """Decrypt env vars ciphertext back to key=value lines."""
    if not ciphertext.strip():
        return ""
    fernet = _get_fernet()
    return fernet.decrypt(ciphertext.encode()).decode()


def _now_tz() -> str:
    """Return current time as ISO string in configured timezone."""
    return datetime.now(TZ).isoformat()


# ---------------------------------------------------------------------------
# SQLite helpers
# ---------------------------------------------------------------------------


def _get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS agents (
            id TEXT PRIMARY KEY,
            agent_name TEXT NOT NULL,
            creator_name TEXT NOT NULL DEFAULT '',
            docker_image TEXT NOT NULL,
            env_vars_encrypted TEXT NOT NULL DEFAULT '',
            include_in_pretournament INTEGER NOT NULL DEFAULT 1,
            registered_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            notes TEXT DEFAULT ''
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS games (
            id TEXT PRIMARY KEY,
            played_at TEXT NOT NULL,
            p0_agent_id TEXT,
            p1_agent_id TEXT,
            p0_name TEXT,
            p1_name TEXT,
            winner INTEGER,
            win_reason TEXT,
            final_turn INTEGER,
            replay_file TEXT
        )
    """)
    # Migration: rename team_name → agent_name if old schema
    try:
        cols = [row[1] for row in conn.execute("PRAGMA table_info(agents)").fetchall()]
        if "team_name" in cols and "agent_name" not in cols:
            conn.execute("ALTER TABLE agents RENAME COLUMN team_name TO agent_name")
        if "env_vars" in cols and "env_vars_encrypted" not in cols:
            conn.execute("ALTER TABLE agents ADD COLUMN env_vars_encrypted TEXT NOT NULL DEFAULT ''")
            rows = conn.execute("SELECT id, env_vars FROM agents").fetchall()
            for row in rows:
                try:
                    plain = json.loads(row[0]) if row[1] else {}
                    if plain:
                        env_text = "\n".join(f"{k}={v}" for k, v in plain.items())
                        enc = _encrypt_env_vars(env_text)
                        conn.execute("UPDATE agents SET env_vars_encrypted=? WHERE id=?", (enc, row[0]))
                except Exception:
                    pass
        conn.commit()
    except Exception:
        pass
    return conn


# ---------------------------------------------------------------------------
# Auth middleware
# ---------------------------------------------------------------------------

LOGIN_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>StarCubes Tournament</title>
<style>
body{background:#1a1a2e;color:#fff;font-family:monospace;display:flex;
align-items:center;justify-content:center;height:100vh;margin:0}
.box{text-align:center}
h1{font-size:1.6rem;margin-bottom:1.5rem}
input{background:#16213e;color:#fff;border:1px solid #0f3460;padding:.6rem 1rem;
font-family:monospace;font-size:1rem;width:240px;display:block;margin:.8rem auto}
button{background:#e94560;color:#fff;border:none;padding:.6rem 1.5rem;
font-family:monospace;font-size:1rem;cursor:pointer}
button:hover{background:#c73650}
.err{color:#e94560;margin-top:.8rem}
</style></head>
<body><div class="box">
<h1>StarCubes Tournament</h1>
<form method="post" action="/login">
<input type="password" name="code" placeholder="Access Code" autofocus>
<button type="submit">Enter</button>
</form>
{error}
</div></body></html>"""


def _verify_session(request: Request) -> str | None:
    """Returns 'admin' or 'authenticated' or None."""
    token = request.cookies.get("session")
    if not token:
        return None
    try:
        data = _serializer.loads(token, salt=SALT, max_age=COOKIE_MAX_AGE)
        return data
    except (BadSignature, SignatureExpired):
        return None


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path.startswith("/login"):
            return await call_next(request)
        role = _verify_session(request)
        if not role:
            return RedirectResponse("/login", status_code=302)
        # Admin-only routes
        if path.startswith("/admin") and role != "admin":
            return RedirectResponse("/login", status_code=302)
        request.state.role = role
        return await call_next(request)


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(title="StarCubes Game Server")
app.add_middleware(AuthMiddleware)

# Serve viz/ as static files
if _os.path.isdir(_viz_dir):
    app.mount("/viz", StaticFiles(directory=_viz_dir), name="viz")


# ---------------------------------------------------------------------------
# Auth routes
# ---------------------------------------------------------------------------

@app.get("/login", response_class=HTMLResponse)
async def login_page():
    return LOGIN_PAGE.replace("{error}", "")


@app.post("/login")
async def login_post(request: Request):
    form = await request.form()
    code = form.get("code", "")
    # Admin code (if configured)
    if ADMIN_CODE and code == ADMIN_CODE:
        token = _serializer.dumps("admin", salt=SALT)
        resp = RedirectResponse("/", status_code=302)
        resp.set_cookie("session", token, max_age=COOKIE_MAX_AGE, httponly=True)
        return resp
    if code == ACCESS_CODE:
        token = _serializer.dumps("authenticated", salt=SALT)
        resp = RedirectResponse("/", status_code=302)
        resp.set_cookie("session", token, max_age=COOKIE_MAX_AGE, httponly=True)
        return resp
    html = LOGIN_PAGE.replace("{error}", '<p class="err">Invalid access code</p>')
    return HTMLResponse(html, status_code=401)


@app.get("/logout")
async def logout():
    resp = RedirectResponse("/login", status_code=302)
    resp.delete_cookie("session")
    return resp


# ---------------------------------------------------------------------------
# Shared styles & nav
# ---------------------------------------------------------------------------

_NAV_CSS = """body{background:#1a1a2e;color:#fff;font-family:monospace;padding:2rem}
h1{font-size:1.6rem;margin-bottom:1rem}
h2{font-size:1.2rem;margin-top:2rem;margin-bottom:.5rem;color:#7af}
nav{margin-bottom:1.5rem}
nav a{color:#e94560;margin-right:1.5rem;text-decoration:none;font-size:1rem}
nav a:hover{text-decoration:underline}
table{border-collapse:collapse;width:100%;margin-top:.5rem}
th,td{border:1px solid #0f3460;padding:.4rem .7rem;text-align:left;font-size:.85rem}
th{background:#16213e}
a{color:#e94560}
form.submit-form input,form.submit-form select,form.submit-form textarea{background:#16213e;color:#fff;border:1px solid #0f3460;padding:.5rem;font-family:monospace;width:100%;margin:.3rem 0}
form.submit-form button{background:#e94560;color:#fff;border:none;padding:.6rem 1.5rem;font-family:monospace;cursor:pointer;margin-top:.5rem}
form.submit-form button:hover{background:#c73650}
form.submit-form label{display:block;margin-top:.8rem;color:#7af;font-size:.85rem}
.msg{padding:.5rem 1rem;border-radius:4px;margin-bottom:1rem}
.msg.ok{background:#143014;border:1px solid #2a5a2a}
.msg.err{background:#301414;border:1px solid #5a2a2a}
.security-note{background:#1a1a30;border:1px solid #336;border-radius:4px;padding:.6rem .9rem;margin:.6rem 0;color:#99b;font-size:.8rem;line-height:1.5}"""


def _nav_html(role: str = "authenticated") -> str:
    admin_link = '<a href="/admin">Admin</a>' if role == "admin" else ""
    return f'<nav><a href="/">Battle History</a><a href="/agents">Agents</a><a href="/submit">Submit Agent</a><a href="/replays">Replays</a><a href="/viewer">Viewer</a>{admin_link}<a href="/logout">Logout</a></nav>'


def _fmt_dt(iso: str) -> str:
    """Format an ISO datetime string to configured timezone."""
    try:
        dt = datetime.fromisoformat(iso).astimezone(TZ)
        return dt.strftime("%Y-%m-%d %H:%M %Z")
    except Exception:
        return iso[:16]


# ---------------------------------------------------------------------------
# Home (Battle History)
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    role = getattr(request.state, "role", "authenticated")
    db = _get_db()
    games_rows = db.execute("SELECT * FROM games ORDER BY played_at DESC LIMIT 20").fetchall()
    agents_rows = db.execute("SELECT * FROM agents ORDER BY registered_at DESC").fetchall()
    db.close()

    game_html = ""
    for g in games_rows:
        w = g["winner"]
        p0n = g["p0_name"] or "Agent 1"
        p1n = g["p1_name"] or "Agent 2"
        if w == 0:
            winner_str = f'<span style="color:#4af">{p0n} wins</span>'
        elif w == 1:
            winner_str = f'<span style="color:#f64">{p1n} wins</span>'
        else:
            winner_str = "Draw"
        replay_link = ""
        if g["replay_file"]:
            replay_link = f'<a href="/viewer?replay=/viz/{g["replay_file"]}">▶ Watch</a>'
        game_html += f'<tr><td>{_fmt_dt(g["played_at"])}</td><td class="p0c">{p0n}</td><td class="p1c">{p1n}</td><td>{winner_str}</td><td>{g["win_reason"] or ""}</td><td>{g["final_turn"] or ""}</td><td>{replay_link}</td></tr>\n'
    if not game_html:
        game_html = '<tr><td colspan="7" style="text-align:center;color:#666">No games played yet</td></tr>'

    agent_html = ""
    for a in agents_rows:
        pre = "✓" if a["include_in_pretournament"] else "—"
        agent_html += f'<tr><td>{a["agent_name"]}</td><td>{a["creator_name"]}</td><td>{pre}</td><td>{_fmt_dt(a["registered_at"])}</td></tr>\n'
    if not agent_html:
        agent_html = '<tr><td colspan="4" style="text-align:center;color:#666">No agents registered yet</td></tr>'

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>StarCubes Tournament</title>
<style>{_NAV_CSS} .p0c{{color:#4af}} .p1c{{color:#f64}}</style></head>
<body>
<h1>⬡ StarCubes Tournament</h1>
{_nav_html(role)}
<h2>Battle History</h2>
<table>
<tr><th>Date</th><th>Agent 1</th><th>Agent 2</th><th>Winner</th><th>Reason</th><th>Turn</th><th>Replay</th></tr>
{game_html}
</table>
<h2>Registered Agents</h2>
<table>
<tr><th>Agent</th><th>Creator</th><th>Pre-tournament</th><th>Registered</th></tr>
{agent_html}
</table>
</body></html>"""


# Active admin match (only one at a time)
_active_match: Dict[str, Any] | None = None


class StartGameRequest(BaseModel):
    agent1_url: str
    agent2_url: str
    agent1_name: Optional[str] = None
    agent2_name: Optional[str] = None
    grid_size: list[int] = [32, 32, 32]
    starting_cubes: int = 30
    turn_limit: int = 200
    num_hazards: int = 50
    seed: Optional[int] = None


@app.post("/start_game")
async def start_game(request: StartGameRequest) -> Dict[str, Any]:
    """Start a new game between two agents."""
    state = create_game(
        grid_size=tuple(request.grid_size),  # type: ignore[arg-type]
        starting_cubes=request.starting_cubes,
        turn_limit=request.turn_limit,
        num_hazards=request.num_hazards,
        seed=request.seed,
    )

    p0_name = request.agent1_name or request.agent1_url
    p1_name = request.agent2_name or request.agent2_url
    recorder = ReplayRecorder(state.game_id, list(state.grid.size), p0_name=p0_name, p1_name=p1_name)

    result = await run_game(
        state=state,
        agent1_url=request.agent1_url,
        agent2_url=request.agent2_url,
        recorder=recorder,
    )

    # Save replay to disk
    meta = result.get("metadata", {})
    game_id = meta.get("game_id", state.game_id)
    replay_file = f"{game_id}.json"
    replay_path = _os.path.join(_viz_dir, replay_file)
    _os.makedirs(_viz_dir, exist_ok=True)
    with open(replay_path, "w") as f:
        json.dump(result, f)

    # Record game in DB
    now = _now_tz()
    db = _get_db()
    db.execute(
        "INSERT OR REPLACE INTO games (id, played_at, p0_agent_id, p1_agent_id, p0_name, p1_name, winner, win_reason, final_turn, replay_file) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (game_id, now, request.agent1_url, request.agent2_url, p0_name, p1_name,
         meta.get("winner"), meta.get("win_reason"), meta.get("final_turn"), replay_file),
    )
    db.commit()
    db.close()

    return result


async def run_game(
    state: GameState,
    agent1_url: str,
    agent2_url: str,
    recorder: ReplayRecorder,
    timeout: float = 30.0,
) -> Dict[str, Any]:
    """Run a complete game between two agents. Returns replay dict."""
    agent_urls = {0: agent1_url, 1: agent2_url}

    async with httpx.AsyncClient(timeout=timeout) as client:
        # Send game_start to both agents
        p0_start = build_game_start_payload(state, 0)
        p1_start = build_game_start_payload(state, 1)

        try:
            await asyncio.gather(
                client.post(f"{agent_urls[0]}/game_start", json=p0_start),
                client.post(f"{agent_urls[1]}/game_start", json=p1_start),
            )
        except httpx.HTTPError as e:
            raise HTTPException(status_code=502, detail=f"Failed to contact agent: {e}")

        # Game loop
        while not state.game_over:
            p0_payload = build_turn_payload(state, 0)
            p1_payload = build_turn_payload(state, 1)

            p0_thoughts = ""
            p1_thoughts = ""
            p0_moves: Dict[str, str] = {}
            p1_moves: Dict[str, str] = {}

            try:
                p0_resp, p1_resp = await asyncio.gather(
                    client.post(f"{agent_urls[0]}/turn", json=p0_payload),
                    client.post(f"{agent_urls[1]}/turn", json=p1_payload),
                )

                p0_data = p0_resp.json()
                p1_data = p1_resp.json()

                p0_thoughts = p0_data.get("thoughts", "")
                p1_thoughts = p1_data.get("thoughts", "")

                for move in p0_data.get("moves", []):
                    p0_moves[move["cube_id"]] = move["direction"]
                for move in p1_data.get("moves", []):
                    p1_moves[move["cube_id"]] = move["direction"]

            except httpx.TimeoutException:
                pass
            except httpx.HTTPError:
                pass

            resolve_turn(state, p0_moves, p1_moves)
            recorder.record_turn(state, p0_thoughts, p1_thoughts)

        # Send game_end to both agents
        try:
            await asyncio.gather(
                client.post(f"{agent_urls[0]}/game_end", json=build_game_end_payload(state, 0)),
                client.post(f"{agent_urls[1]}/game_end", json=build_game_end_payload(state, 1)),
            )
        except httpx.HTTPError:
            pass

    recorder.record_end(state)
    return recorder.to_dict()


# ---------------------------------------------------------------------------
# Agent registration (API)
# ---------------------------------------------------------------------------

def _image_base(docker_image: str) -> str:
    image = docker_image.split("@")[0]
    if ":" in image.split("/")[-1]:
        image = image.rsplit(":", 1)[0]
    return image


class RegisterAgentRequest(BaseModel):
    agent_name: str
    creator_name: str
    docker_image: str
    env_vars: Dict[str, str] = {}
    include_in_pretournament: bool = True
    notes: str = ""


@app.post("/register")
async def register_agent(req: RegisterAgentRequest):
    agent_id = _image_base(req.docker_image)
    now = _now_tz()
    env_text = "\n".join(f"{k}={v}" for k, v in req.env_vars.items()) if req.env_vars else ""
    env_enc = _encrypt_env_vars(env_text)
    db = _get_db()
    existing = db.execute("SELECT id FROM agents WHERE id = ?", (agent_id,)).fetchone()
    if existing:
        db.execute(
            "UPDATE agents SET agent_name=?, creator_name=?, docker_image=?, env_vars_encrypted=?, include_in_pretournament=?, notes=?, updated_at=? WHERE id=?",
            (req.agent_name, req.creator_name, req.docker_image, env_enc,
             int(req.include_in_pretournament), req.notes, now, agent_id),
        )
        db.commit()
        db.close()
        return {"id": agent_id, "agent_name": req.agent_name, "status": "updated"}
    else:
        db.execute(
            "INSERT INTO agents (id, agent_name, creator_name, docker_image, env_vars_encrypted, include_in_pretournament, registered_at, updated_at, notes) VALUES (?,?,?,?,?,?,?,?,?)",
            (agent_id, req.agent_name, req.creator_name, req.docker_image, env_enc,
             int(req.include_in_pretournament), now, now, req.notes),
        )
        db.commit()
        db.close()
        return {"id": agent_id, "agent_name": req.agent_name, "status": "created"}


@app.get("/agents/{agent_id}")
async def get_agent(agent_id: str):
    db = _get_db()
    row = db.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
    db.close()
    if not row:
        raise HTTPException(status_code=404, detail="Agent not found")
    return {
        "id": row["id"],
        "agent_name": row["agent_name"],
        "creator_name": row["creator_name"],
        "docker_image": row["docker_image"],
        "include_in_pretournament": bool(row["include_in_pretournament"]),
        "registered_at": row["registered_at"],
        "updated_at": row["updated_at"],
        "notes": row["notes"],
    }


@app.get("/agents", response_class=HTMLResponse)
async def list_agents(request: Request):
    role = getattr(request.state, "role", "authenticated")
    db = _get_db()
    rows = db.execute("SELECT * FROM agents ORDER BY registered_at DESC").fetchall()
    db.close()
    table_rows = ""
    for r in rows:
        pre = "✓" if r["include_in_pretournament"] else "—"
        table_rows += f"<tr><td>{r['agent_name']}</td><td>{r['creator_name']}</td><td>{pre}</td><td>{_fmt_dt(r['registered_at'])}</td><td>{r['notes']}</td></tr>\n"
    if not table_rows:
        table_rows = '<tr><td colspan="5" style="text-align:center;color:#666">No agents registered yet</td></tr>'
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Registered Agents — StarCubes</title>
<style>{_NAV_CSS}</style></head>
<body>
<h1>⬡ Registered Agents</h1>
{_nav_html(role)}
<table><tr><th>Agent</th><th>Creator</th><th>Pre-tournament</th><th>Registered</th><th>Notes</th></tr>
{table_rows}
</table>
</body></html>"""


# ---------------------------------------------------------------------------
# Submit (agent registration form)
# ---------------------------------------------------------------------------

_ENV_SECURITY_NOTE = """<div class="security-note">
🔒 <strong>Security:</strong> Environment variables are encrypted at rest using AES-256 (Fernet).
They are only decrypted when your agent runs inside a sandboxed Docker container.
Other participants can never view your env vars.
</div>"""


@app.get("/submit", response_class=HTMLResponse)
async def submit_form(request: Request):
    role = getattr(request.state, "role", "authenticated")
    return _submit_page(role)


@app.post("/submit", response_class=HTMLResponse)
async def submit_post(request: Request):
    role = getattr(request.state, "role", "authenticated")
    form = await request.form()
    agent_name = form.get("agent_name", "").strip()
    creator_name = form.get("creator_name", "").strip()
    docker_image = form.get("docker_image", "").strip()
    notes = form.get("notes", "").strip()
    env_vars_raw = form.get("env_vars", "").strip()
    include_pre = form.get("include_in_pretournament") == "on"

    if not agent_name or not creator_name or not docker_image:
        return _submit_page(role, error="Agent name, creator name, and docker image are required.")

    env_enc = ""
    if env_vars_raw:
        bad_lines = [l for l in env_vars_raw.splitlines() if l.strip() and "=" not in l]
        if bad_lines:
            return _submit_page(role, error=f"Invalid env var lines (must be KEY=VALUE): {', '.join(bad_lines[:3])}")
        try:
            env_enc = _encrypt_env_vars(env_vars_raw)
        except Exception as e:
            return _submit_page(role, error=f"Failed to encrypt env vars: {e}")

    agent_id = _image_base(docker_image)
    now = _now_tz()
    db = _get_db()
    existing = db.execute("SELECT id FROM agents WHERE id = ?", (agent_id,)).fetchone()
    if existing:
        db.execute(
            "UPDATE agents SET agent_name=?, creator_name=?, docker_image=?, env_vars_encrypted=?, include_in_pretournament=?, notes=?, updated_at=? WHERE id=?",
            (agent_name, creator_name, docker_image, env_enc, int(include_pre), notes, now, agent_id),
        )
        msg = f"Agent updated: {agent_name}"
    else:
        db.execute(
            "INSERT INTO agents (id, agent_name, creator_name, docker_image, env_vars_encrypted, include_in_pretournament, registered_at, updated_at, notes) VALUES (?,?,?,?,?,?,?,?,?)",
            (agent_id, agent_name, creator_name, docker_image, env_enc, int(include_pre), now, now, notes),
        )
        msg = f"Agent registered: {agent_name}"
    db.commit()
    db.close()
    return _submit_page(role, success=msg)


def _submit_page(role: str, error: str = "", success: str = "") -> HTMLResponse:
    msg_html = ""
    if error:
        msg_html = f'<div class="msg err">{error}</div>'
    if success:
        msg_html = f'<div class="msg ok">{success}</div>'
    return HTMLResponse(f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Submit Agent — StarCubes</title>
<style>{_NAV_CSS}</style></head>
<body>
<h1>⬡ Submit Agent</h1>
{_nav_html(role)}
{msg_html}
<form class="submit-form" method="post" action="/submit" style="max-width:520px">
<label>Agent Name</label>
<input name="agent_name" required placeholder="e.g. The Destroyers">
<label>Creator Name</label>
<input name="creator_name" required placeholder="Your real name">
<label>Docker Image</label>
<input name="docker_image" required placeholder="e.g. dockerhub-user/my-agent:latest">
<p style="color:#666;font-size:.75rem;margin:.2rem 0">Re-submitting with the same image base overwrites your previous registration.</p>
<label>Environment Variables <span style="color:#666;font-weight:normal">(optional — one KEY=VALUE per line)</span></label>
<textarea name="env_vars" rows="5" placeholder="API_KEY=your-key-here&#10;MODEL=gpt-4o&#10;ENDPOINT=https://api.example.com"></textarea>
{_ENV_SECURITY_NOTE}
<label>Notes (optional)</label>
<input name="notes" placeholder="Brief description of your agent's strategy">
<label style="display:flex;align-items:center;gap:.5rem;margin-top:1rem">
<input type="checkbox" name="include_in_pretournament" checked style="width:auto"> Include in pre-tournament practice rounds
</label>
<button type="submit">Register Agent</button>
</form>
</body></html>""")


# ---------------------------------------------------------------------------
# Admin page
# ---------------------------------------------------------------------------

@app.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request):
    role = getattr(request.state, "role", "authenticated")
    db = _get_db()
    agents_rows = db.execute("SELECT * FROM agents ORDER BY registered_at DESC").fetchall()
    games_rows = db.execute("SELECT * FROM games ORDER BY played_at DESC LIMIT 50").fetchall()
    db.close()

    agent_html = ""
    for a in agents_rows:
        pre = "✓" if a["include_in_pretournament"] else "—"
        has_env = "🔒 (encrypted)" if a["env_vars_encrypted"] else "—"
        agent_html += f"<tr><td>{a['agent_name']}</td><td>{a['creator_name']}</td><td><code>{a['docker_image']}</code></td><td>{has_env}</td><td>{pre}</td><td>{_fmt_dt(a['registered_at'])}</td><td>{a['notes']}</td></tr>\n"
    if not agent_html:
        agent_html = '<tr><td colspan="7" style="text-align:center;color:#666">No agents</td></tr>'

    game_html = ""
    for g in games_rows:
        w = g["winner"]
        winner_str = (g["p0_name"] if w == 0 else (g["p1_name"] if w == 1 else "Draw")) or str(w)
        replay_link = f'<a href="/viewer?replay=/viz/{g["replay_file"]}">▶</a>' if g["replay_file"] else ""
        game_html += f"<tr><td>{_fmt_dt(g['played_at'])}</td><td>{g['p0_name']}</td><td>{g['p1_name']}</td><td>{winner_str}</td><td>{g['win_reason'] or ''}</td><td>{g['final_turn'] or ''}</td><td>{replay_link}</td></tr>\n"
    if not game_html:
        game_html = '<tr><td colspan="7" style="text-align:center;color:#666">No games yet</td></tr>'

    match_status = ""
    if _active_match:
        m = _active_match
        if m["done"]:
            match_status = f'<div class="msg ok">Last match: {m["p0"]} vs {m["p1"]} — {m.get("result", "complete")}</div>'
        else:
            match_status = f'<div class="msg" style="background:#1a1a30;border:1px solid #335">⏳ Running: {m["p0"]} vs {m["p1"]}...</div>'

    agent_options = "".join(
        f'<option value="{a["agent_name"]}">{a["agent_name"]}</option>' for a in agents_rows
    )

    return HTMLResponse(f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Admin — StarCubes</title>
<style>{_NAV_CSS} code{{color:#7af}}
.run-form {{display:flex;gap:.8rem;align-items:end;flex-wrap:wrap;margin:1rem 0}}
.run-form label {{display:block;color:#7af;font-size:.8rem;margin-bottom:.2rem}}
.run-form select,.run-form input {{background:#16213e;color:#fff;border:1px solid #0f3460;padding:.4rem .6rem;font-family:monospace;font-size:.9rem}}
.run-form button {{background:#e94560;color:#fff;border:none;padding:.5rem 1.2rem;font-family:monospace;cursor:pointer;font-size:.9rem}}
.run-form button:hover {{background:#c73650}}
</style>
{('<meta http-equiv="refresh" content="15">' if _active_match and not _active_match["done"] else '')}
</head>
<body>
<h1>⬡ Admin</h1>
{_nav_html(role)}

<h2>🎮 Run Single Match</h2>
{match_status}
<form class="run-form" method="post" action="/admin/run">
<div><label>Agent 1</label><select name="agent1">{agent_options}</select></div>
<div><label>Agent 2</label><select name="agent2">{agent_options}</select></div>
<div><label>Grid</label><input name="grid" value="32" size="4"></div>
<div><label>Cubes</label><input name="cubes" value="30" size="4"></div>
<div><label>Turns</label><input name="turns" value="200" size="4"></div>
<div><label>Seed</label><input name="seed" value="" size="6" placeholder="random"></div>
<div><button type="submit">▶ Run Match</button></div>
</form>

<h2>Agents (full details)</h2>
<table><tr><th>Agent</th><th>Creator</th><th>Docker Image</th><th>Env Vars</th><th>Pre-tourney</th><th>Registered</th><th>Notes</th></tr>
{agent_html}
</table>

<h2>Games</h2>
<table><tr><th>Date</th><th>Agent 1</th><th>Agent 2</th><th>Winner</th><th>Reason</th><th>Turn</th><th>Replay</th></tr>
{game_html}
</table>
</body></html>""")


# ---------------------------------------------------------------------------
# Admin match runner
# ---------------------------------------------------------------------------

@app.post("/admin/run")
async def admin_run_match(request: Request):
    global _active_match
    role = getattr(request.state, "role", "authenticated")
    if role != "admin":
        return RedirectResponse("/login", status_code=302)

    if _active_match and not _active_match["done"]:
        return RedirectResponse("/admin", status_code=302)

    form = await request.form()
    agent1_name = form.get("agent1", "")
    agent2_name = form.get("agent2", "")
    grid = int(form.get("grid", 32))
    cubes = int(form.get("cubes", 30))
    turns = int(form.get("turns", 200))
    seed_str = form.get("seed", "").strip()
    seed = int(seed_str) if seed_str else None

    if agent1_name == agent2_name:
        return RedirectResponse("/admin", status_code=302)

    db = _get_db()
    a1 = db.execute("SELECT * FROM agents WHERE agent_name = ? COLLATE NOCASE", (agent1_name,)).fetchone()
    a2 = db.execute("SELECT * FROM agents WHERE agent_name = ? COLLATE NOCASE", (agent2_name,)).fetchone()
    db.close()

    if not a1 or not a2:
        return RedirectResponse("/admin", status_code=302)

    _active_match = {
        "p0": agent1_name, "p1": agent2_name,
        "done": False, "result": None,
    }

    import asyncio as _aio

    async def _run_bg():
        global _active_match
        try:
            state = create_game(
                grid_size=(grid, grid, grid),
                starting_cubes=cubes,
                turn_limit=turns,
                num_hazards=50,
                seed=seed,
            )
            recorder = ReplayRecorder(
                state.game_id, [grid, grid, grid],
                p0_name=agent1_name, p1_name=agent2_name,
            )

            # Find agent ports from running Docker containers
            port_map = {}
            for row in [a1, a2]:
                name_lower = row["agent_name"].lower()
                try:
                    result = subprocess.run(
                        ["docker", "port", f"starcubes-{name_lower}-1", "8080"],
                        capture_output=True, text=True, timeout=5,
                    )
                    if result.returncode == 0 and result.stdout.strip():
                        port = result.stdout.strip().split(":")[-1]
                        port_map[row["agent_name"]] = int(port)
                except Exception:
                    pass

            if agent1_name not in port_map or agent2_name not in port_map:
                _active_match["done"] = True
                _active_match["result"] = f"Error: agents not running. Found ports: {port_map}"
                return

            a1_url = f"http://localhost:{port_map[agent1_name]}"
            a2_url = f"http://localhost:{port_map[agent2_name]}"

            result = await run_game(
                state=state,
                agent1_url=a1_url,
                agent2_url=a2_url,
                recorder=recorder,
            )

            meta = result.get("metadata", {})
            game_id = meta.get("game_id", state.game_id)
            replay_file = f"{game_id}.json"
            replay_path = _os.path.join(_viz_dir, replay_file)
            with open(replay_path, "w") as f:
                json.dump(result, f)

            now = _now_tz()
            db2 = _get_db()
            db2.execute(
                "INSERT OR REPLACE INTO games (id, played_at, p0_agent_id, p1_agent_id, p0_name, p1_name, winner, win_reason, final_turn, replay_file) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (game_id, now, a1_url, a2_url, agent1_name, agent2_name,
                 meta.get("winner"), meta.get("win_reason"), meta.get("final_turn"), replay_file),
            )
            db2.commit()
            db2.close()

            w = meta.get("winner")
            wn = agent1_name if w == 0 else (agent2_name if w == 1 else "Draw")
            _active_match["done"] = True
            _active_match["result"] = f"{wn} wins — turn {meta.get('final_turn')}, {meta.get('win_reason')}"

        except Exception as e:
            _active_match["done"] = True
            _active_match["result"] = f"Error: {e}"

    _aio.ensure_future(_run_bg())
    return RedirectResponse("/admin", status_code=302)


# ---------------------------------------------------------------------------
# Games listing (JSON)
# ---------------------------------------------------------------------------

@app.get("/games")
async def list_games():
    db = _get_db()
    rows = db.execute("SELECT * FROM games ORDER BY played_at DESC LIMIT 50").fetchall()
    db.close()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Viewer route
# ---------------------------------------------------------------------------

@app.get("/viewer", response_class=HTMLResponse)
async def viewer():
    viewer_path = _os.path.join(_viz_dir, "index.html")
    if _os.path.exists(viewer_path):
        with open(viewer_path, "r") as f:
            return HTMLResponse(f.read())
    raise HTTPException(status_code=404, detail="Viewer not found")


# ---------------------------------------------------------------------------
# Replays listing
# ---------------------------------------------------------------------------

@app.get("/replays", response_class=HTMLResponse)
async def list_replays(request: Request):
    role = getattr(request.state, "role", "authenticated")
    replays_dir = _os.path.join(_viz_dir, "replays")
    files = []
    if _os.path.isdir(replays_dir):
        for fname in _os.listdir(replays_dir):
            fpath = _os.path.join(replays_dir, fname)
            if _os.path.isfile(fpath) and fname.endswith(".json") and fname != "manifest.json":
                stat = _os.stat(fpath)
                files.append((fname, stat.st_size, stat.st_mtime))
    files.sort(key=lambda x: x[2], reverse=True)

    table_rows = ""
    for fname, size, mtime in files:
        size_str = f"{size / 1024:.1f} KB" if size < 1024 * 1024 else f"{size / (1024*1024):.1f} MB"
        dt = datetime.fromtimestamp(mtime, tz=TZ)
        date_str = dt.strftime("%Y-%m-%d %H:%M %Z")
        table_rows += f'<tr><td><a href="/viewer?replay=/viz/replays/{fname}">{fname}</a></td><td>{size_str}</td><td>{date_str}</td></tr>\n'
    if not table_rows:
        table_rows = '<tr><td colspan="3" style="text-align:center">No replay files found</td></tr>'

    return HTMLResponse(f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Replays — StarCubes</title>
<style>{_NAV_CSS}</style></head>
<body>
<h1>⬡ Replays</h1>
{_nav_html(role)}
<table><tr><th>Filename</th><th>Size</th><th>Last Modified</th></tr>
{table_rows}
</table>
</body></html>""")
