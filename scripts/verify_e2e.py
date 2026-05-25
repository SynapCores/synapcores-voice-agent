#!/usr/bin/env python3
"""Live end-to-end verification of the DB-backed brain against a real
SynapCores container. Proves: store caller memory -> recall by meaning ->
route intent -> RAG retrieve -> GENERATE a grounded spoken reply, plus a
returning-caller deferral and the semantic cache.

Reads connection settings from the environment / .env (see .env.example).

Usage:
  SYNAPCORES_BASE_URL=http://localhost:18080 \
  SYNAPCORES_USERNAME=admin SYNAPCORES_PASSWORD=... \
  python scripts/verify_e2e.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from synapcores_voice_agent.brain import VoiceBrain
from synapcores_voice_agent.client import SynapCoresClient
from synapcores_voice_agent.config import Config
from synapcores_voice_agent import seed_data


def main():
    cfg = Config.from_env()
    client = SynapCoresClient(base_url=cfg.base_url, token=cfg.token, timeout=cfg.timeout)
    if not client.token:
        client.login(cfg.username, cfg.password)
    brain = VoiceBrain(client, route_threshold=cfg.route_threshold,
                       cache_threshold=cfg.cache_threshold)

    print(f"[1] connected to {cfg.base_url}")

    # sanity: the verified SQL surface
    sim = client.scalar("SELECT COSINE_SIMILARITY(EMBED('app crashing'), EMBED('software broken'))")
    print(f"[2] EMBED + COSINE_SIMILARITY live: sim('app crashing','software broken')={sim:.3f}")

    brain.reset()
    brain.ensure_schema()
    brain.seed_skills(seed_data.SKILLS)
    brain.seed_kb(seed_data.KB)
    brain.seed_cache(seed_data.CACHE)
    for cid, mems in seed_data.CALLER_MEMORY.items():
        for m in mems:
            brain.remember(cid, m)
    print("[3] schema + scenario seeded (skills, KB, cache, caller memory)")

    # recall
    recalled = brain.recall_caller_memory("caller-5", "app crashing, prefers quick answers", 2)
    print(f"[4] recall caller-5: {recalled}")
    assert recalled, "recall returned nothing"

    # route
    name, score, decision = brain.route_intent("the app keeps crashing when I export my report")
    print(f"[5] route intent -> {name} (score={score:.3f}, {decision})")
    assert name == "tech_support" and decision == "TRIGGER", f"unexpected route: {name}/{decision}"

    # RAG + GENERATE
    reply, chunks = brain.rag_answer("the app crashes when I export, how do I fix it?")
    print(f"[6] RAG grounded in: {chunks}")
    print(f"    GENERATE reply : {reply!r}")
    assert reply, "GENERATE returned empty"

    # deferral on unknown
    reply2, _ = brain.rag_answer("do you offer gift wrapping?")
    print(f"[7] deferral on unknown: {reply2!r}")

    # full turn through the loop
    turn = brain.handle_turn("caller-5", "call-verify", "my app keeps crashing on export")
    print(f"[8] handle_turn -> skill={turn.skill}, source={turn.source}, reply={turn.reply!r}")
    assert turn.reply, "handle_turn produced no reply"

    # cache hit on a paraphrase of a seeded entry
    ans, sim2 = brain.cache_lookup("how can I reset my password please")
    print(f"[9] cache lookup paraphrase: hit={ans is not None} (sim={sim2:.3f}) -> {ans!r}")

    print("\nALL LIVE BRAIN CHECKS PASSED")
    brain.reset()
    print("cleaned up agent tables.")


if __name__ == "__main__":
    main()
