"""Browser voice console — real-time turn flow over WebSockets.

SynapCores stays the brain (the unchanged ``VoiceBrain``); the BROWSER is the
ears + mouth via the Web Speech API. This module is the thin transport that:

  * serves the dark "voice console" UI (``web/``) and the WebSocket on ONE
    aiohttp port (so there is no CORS to configure), and
  * relays one REAL brain turn per spoken utterance over ``WS /ws``.

Per turn the server streams, in order:
  {"type":"thinking"}                                 (UI shows the brain working)
  {"type":"brain", recalled_memory, skill, ...}       (the agentic-memory reveal)
  {"type":"reply", "text": <reply>}                   (the browser speaks this)

``VoiceBrain.handle_turn`` is synchronous (it makes blocking HTTP calls to
SynapCores), so it is run on a thread via ``loop.run_in_executor`` to keep the
event loop responsive.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aiohttp import WSMsgType, web

from .brain import T_KB, T_SKILLS, VoiceBrain
from .client import SynapCoresClient
from .config import Config
from . import seed_data

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

# Brand shown in the UI (header, page title, avatar). Override with COMPANY_NAME.
COMPANY_NAME = os.environ.get("COMPANY_NAME", "Northwind").strip() or "Northwind"


# --------------------------------------------------------------------------- #
# Brain bootstrap (built ONCE at startup, shared by every WebSocket)
# --------------------------------------------------------------------------- #
def _connect(cfg: Config) -> SynapCoresClient:
    client = SynapCoresClient(base_url=cfg.base_url, token=cfg.token, timeout=cfg.timeout)
    if not client.token:
        if not (cfg.username and cfg.password):
            sys.exit("ERROR: set SYNAPCORES_TOKEN, or SYNAPCORES_USERNAME + "
                     "SYNAPCORES_PASSWORD in your .env / environment.")
        client.login(cfg.username, cfg.password)
    return client


def build_brain(cfg: Config) -> VoiceBrain:
    """Connect, ensure the schema, and auto-seed the Acme scenario if empty."""
    brain = VoiceBrain(
        _connect(cfg),
        route_threshold=cfg.route_threshold,
        cache_threshold=cfg.cache_threshold,
    )
    brain.ensure_schema()
    # Auto-seed only when the brain has nothing yet, so re-launching is cheap and
    # we never duplicate the demo data.
    skills = brain.db.scalar(f"SELECT COUNT(*) FROM {T_SKILLS}") or 0
    kb = brain.db.scalar(f"SELECT COUNT(*) FROM {T_KB}") or 0
    if int(skills) == 0 and int(kb) == 0:
        brain.seed_skills(seed_data.SKILLS)
        brain.seed_kb(seed_data.KB)
        brain.seed_cache(seed_data.CACHE)
        for caller_id, memories in seed_data.CALLER_MEMORY.items():
            for m in memories:
                brain.remember(caller_id, m)
        print(f"[web] Auto-seeded Acme scenario: {len(seed_data.SKILLS)} skills, "
              f"{len(seed_data.KB)} KB chunks, {len(seed_data.CACHE)} cache entries.")
    else:
        print(f"[web] Brain already populated ({skills} skills, {kb} KB chunks) — "
              f"skipping seed.")
    return brain


# --------------------------------------------------------------------------- #
# HTTP + WebSocket handlers
# --------------------------------------------------------------------------- #
async def index(request: web.Request) -> web.Response:
    return web.FileResponse(WEB_DIR / "index.html")


async def api_info(request: web.Request) -> web.Response:
    """Branding + model metadata for the front-end (company name, embed dim)."""
    brain: VoiceBrain = request.app["brain"]
    return web.json_response({
        "company_name": COMPANY_NAME,
        "embed_dim": brain.embed_dim,
    })


async def ws_handler(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(heartbeat=30.0)
    await ws.prepare(request)

    brain: VoiceBrain = request.app["brain"]
    executor: ThreadPoolExecutor = request.app["executor"]
    loop = asyncio.get_event_loop()

    # Hello: report the live embedding dim so the UI proves it is model-agnostic.
    embed_dim = await loop.run_in_executor(executor, lambda: brain.embed_dim)
    await ws.send_json({
        "type": "info",
        "connected": True,
        "company_name": COMPANY_NAME,
        "embed_dim": embed_dim,
        "model_note": "SynapCores is the brain (recall / route / cache / RAG / "
                      "GENERATE). The browser is ears + mouth via the Web Speech API.",
    })

    async for msg in ws:
        if msg.type == WSMsgType.ERROR:
            print(f"[ws] connection closed with exception {ws.exception()!r}")
            break
        if msg.type != WSMsgType.TEXT:
            continue
        try:
            data = json.loads(msg.data)
        except (json.JSONDecodeError, TypeError):
            await ws.send_json({"type": "error", "message": "invalid JSON frame"})
            continue
        if data.get("type") != "turn":
            continue

        caller_id = (data.get("caller_id") or "sam").strip() or "sam"
        call_id = (data.get("call_id") or "call-web").strip() or "call-web"
        text = (data.get("text") or "").strip()
        if not text:
            await ws.send_json({"type": "error", "message": "empty utterance"})
            continue

        await ws.send_json({"type": "thinking"})
        try:
            turn = await loop.run_in_executor(
                executor, brain.handle_turn, caller_id, call_id, text
            )
        except Exception as exc:  # surface the real error to the console
            await ws.send_json({"type": "error", "message": str(exc)})
            continue

        await ws.send_json({
            "type": "brain",
            "caller_id": turn.caller_id,
            "call_id": turn.call_id,
            "utterance": turn.utterance,
            "recalled_memory": turn.recalled_memory,
            "skill": turn.skill,
            "skill_score": turn.skill_score,
            "skill_decision": turn.skill_decision,
            "cache_hit": turn.cache_hit,
            "cache_similarity": turn.cache_similarity,
            "grounding": turn.grounding,
            "source": turn.source,
        })
        await ws.send_json({"type": "reply", "text": turn.reply})

    return ws


# --------------------------------------------------------------------------- #
# App factory + runner
# --------------------------------------------------------------------------- #
def make_app(cfg: Config) -> web.Application:
    app = web.Application()
    print("[web] connecting to SynapCores brain ...")
    app["brain"] = build_brain(cfg)
    app["executor"] = ThreadPoolExecutor(max_workers=4, thread_name_prefix="brain")

    async def _close_executor(app: web.Application) -> None:
        app["executor"].shutdown(wait=False)

    app.on_cleanup.append(_close_executor)

    app.router.add_get("/", index)
    app.router.add_get("/api/info", api_info)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/", WEB_DIR, show_index=False)
    return app


def run(cfg: Config, host: str = "127.0.0.1", port: int = 8800) -> None:
    app = make_app(cfg)
    web.run_app(app, host=host, port=port, print=None)
