"""Launcher + utilities for the SynapCores voice agent.

DEFAULT (no subcommand): launch the BROWSER voice console — a real-time, spoken
conversation in the browser over a WebSocket, with SynapCores as the brain. The
browser is ears + mouth (Web Speech API); the only step is this launcher, which
starts the server and auto-opens your browser. No command-line conversation.

  python -m synapcores_voice_agent            # launch the browser voice console
  python -m synapcores_voice_agent --port 9000

Utility subcommands (no live conversation here — the conversation is the browser):
  seed                       Create schema + load the support scenario.
  reset                      Drop all agent tables.
  text "<utterance>"         text-as-voice: skip STT, run the brain, TTS the reply.
  file <audio_in> [-o out]   audio-in file -> STT -> brain -> TTS -> audio-out file.
  demo                       Scripted multi-turn returning-caller conversation.

Examples
--------
  python -m synapcores_voice_agent
  python -m synapcores_voice_agent seed
  python -m synapcores_voice_agent text "the app keeps crashing when I export" --caller caller-5
  python -m synapcores_voice_agent demo
"""

from __future__ import annotations

import argparse
import sys
import threading
import webbrowser
from pathlib import Path

from .audio import pick_stt, pick_tts, read_wav_meta
from .brain import VoiceBrain
from .client import SynapCoresClient
from .config import Config
from . import seed_data


def _connect(cfg: Config) -> SynapCoresClient:
    client = SynapCoresClient(base_url=cfg.base_url, token=cfg.token, timeout=cfg.timeout)
    if not client.token:
        if not (cfg.username and cfg.password):
            sys.exit("ERROR: set SYNAPCORES_TOKEN, or SYNAPCORES_USERNAME + "
                     "SYNAPCORES_PASSWORD in your .env / environment.")
        client.login(cfg.username, cfg.password)
    return client


def _brain(cfg: Config) -> VoiceBrain:
    return VoiceBrain(
        _connect(cfg),
        route_threshold=cfg.route_threshold,
        cache_threshold=cfg.cache_threshold,
    )


def cmd_seed(cfg: Config, args) -> None:
    brain = _brain(cfg)
    if args.fresh:
        brain.reset()
    brain.ensure_schema()
    brain.seed_skills(seed_data.SKILLS)
    brain.seed_kb(seed_data.KB)
    brain.seed_cache(seed_data.CACHE)
    for caller_id, memories in seed_data.CALLER_MEMORY.items():
        for m in memories:
            brain.remember(caller_id, m)
    print(f"Seeded: {len(seed_data.SKILLS)} skills, {len(seed_data.KB)} KB chunks, "
          f"{len(seed_data.CACHE)} cache entries, "
          f"{sum(len(v) for v in seed_data.CALLER_MEMORY.values())} caller memories.")


def _print_turn(turn, label: str = "") -> None:
    if label:
        print(f"\n=== {label} ===")
    print(f"  caller said : {turn.utterance!r}")
    if turn.recalled_memory:
        print(f"  recalled    : {turn.recalled_memory}")
    print(f"  routed to   : {turn.skill}  (score={turn.skill_score:.3f}, {turn.skill_decision})")
    if turn.cache_hit:
        print(f"  cache       : HIT (sim={turn.cache_similarity:.3f}) -> no LLM call")
    else:
        print(f"  cache       : miss (sim={turn.cache_similarity:.3f}) -> RAG")
        if turn.grounding:
            print(f"  grounded in : {turn.grounding}")
    print(f"  AGENT REPLY : {turn.reply!r}   [source={turn.source}]")


def cmd_text(cfg: Config, args) -> None:
    brain = _brain(cfg)
    turn = brain.handle_turn(args.caller, args.call, args.utterance)
    _print_turn(turn, "text-as-voice turn")
    # synthesize the reply so the loop is end-to-end even in text mode
    tts = pick_tts(piper_voice=cfg.piper_voice)
    out = Path(args.out) if args.out else Path("out/reply.wav")
    res = tts.synthesize(turn.reply or "I'm sorry, could you say that another way?", out)
    real = "REAL audio" if res.is_real_audio else "STUB (no audio)"
    meta = read_wav_meta(res.path) if res.is_real_audio else ""
    print(f"  TTS         : {res.engine} -> {res.path}  [{real} {meta}]")


def cmd_file(cfg: Config, args) -> None:
    brain = _brain(cfg)
    stt = pick_stt(whisper_model=cfg.whisper_model)
    audio_in = Path(args.audio_in)
    if not audio_in.exists():
        sys.exit(f"ERROR: audio-in file not found: {audio_in}")
    tr = stt.transcribe(audio_in)
    real_in = "REAL audio" if tr.is_real_audio else "STUB (text-as-audio)"
    print(f"STT ({tr.engine}, {real_in}): {tr.text!r}")
    if not tr.text:
        sys.exit("ERROR: empty transcript.")
    turn = brain.handle_turn(args.caller, args.call, tr.text)
    _print_turn(turn, "file harness turn")
    tts = pick_tts(piper_voice=cfg.piper_voice)
    out = Path(args.out) if args.out else Path("out/reply.wav")
    res = tts.synthesize(turn.reply or "I'm sorry, could you say that another way?", out)
    real_out = "REAL audio" if res.is_real_audio else "STUB (no audio)"
    meta = read_wav_meta(res.path) if res.is_real_audio else ""
    print(f"TTS ({res.engine}, {real_out}): {res.path}  {meta}")


def cmd_demo(cfg: Config, args) -> None:
    """Scripted returning-caller conversation: recall -> route -> cache/RAG ->
    deferral on an unknown -> rolling summary."""
    brain = _brain(cfg)
    caller, call = "caller-5", "call-demo-1"
    script = [
        "Hi, it's Sam again. The app keeps crashing whenever I try to export my report.",
        "And how do I reset my password while I'm at it?",
        "Do you offer gift wrapping?",          # not in KB -> deferral
        "What time do you close tonight?",        # paraphrase -> cache/RAG
    ]
    print("Returning-caller demo (caller=caller-5, 'Sam'):")
    for i, utt in enumerate(script, 1):
        turn = brain.handle_turn(caller, call, utt)
        _print_turn(turn, f"Turn {i}")
    summary = brain.rolling_summary(call)
    print(f"\n=== Rolling call summary (GENERATE) ===\n  {summary!r}")


def cmd_reset(cfg: Config, args) -> None:
    brain = _brain(cfg)
    brain.reset()
    print("Dropped all agent tables.")


def cmd_web(cfg: Config, args) -> None:
    """Launch the browser voice console and auto-open the default browser.

    This is the DEFAULT action. After this, the entire conversation happens in
    the browser (mic -> WebSocket -> SynapCores brain -> spoken reply); there is
    no command-line conversation.
    """
    # Imported lazily so the utility subcommands don't require aiohttp.
    from . import web as web_mod

    host = "127.0.0.1"
    port = int(args.port)
    url = f"http://{host}:{port}"

    print("=" * 64)
    print("  SynapCores voice console (real-time, in the browser)")
    print("  Brain : SynapCores over a WebSocket  |  Ears+Mouth : your browser")
    print(f"  Open  : {url}")
    print("  Mic   : Chrome/Edge + microphone (Web Speech API). A typed")
    print("          fallback is shown if speech recognition is unavailable.")
    print("=" * 64)

    if not getattr(args, "no_browser", False):
        # Open the browser shortly after the server starts accepting connections.
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    try:
        web_mod.run(cfg, host=host, port=port)
    except KeyboardInterrupt:
        print("\nShutting down voice console.")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="synapcores_voice_agent",
                                description="Voice agent — SynapCores is the brain. "
                                            "Run with no subcommand to launch the "
                                            "browser voice console.")
    p.add_argument("--env", default=".env", help="path to .env file (default: .env)")
    # Launcher options live on the top-level parser so the default (no subcommand)
    # action can use them without the user remembering a 'web' subcommand.
    p.add_argument("--port", type=int, default=8800,
                   help="port for the browser voice console (default: 8800)")
    p.add_argument("--no-browser", action="store_true",
                   help="do not auto-open the browser (e.g. headless verification)")
    p.set_defaults(func=cmd_web)
    sub = p.add_subparsers(dest="cmd")

    sp = sub.add_parser("seed", help="create schema + load the support scenario")
    sp.add_argument("--fresh", action="store_true", help="drop tables first")
    sp.set_defaults(func=cmd_seed)

    sp = sub.add_parser("text", help="text-as-voice: utterance -> brain -> TTS")
    sp.add_argument("utterance")
    sp.add_argument("--caller", default="caller-5")
    sp.add_argument("--call", default="call-cli")
    sp.add_argument("-o", "--out", default=None)
    sp.set_defaults(func=cmd_text)

    sp = sub.add_parser("file", help="audio-in -> STT -> brain -> TTS -> audio-out")
    sp.add_argument("audio_in")
    sp.add_argument("--caller", default="caller-5")
    sp.add_argument("--call", default="call-file")
    sp.add_argument("-o", "--out", default=None)
    sp.set_defaults(func=cmd_file)

    sp = sub.add_parser("demo", help="scripted multi-turn returning-caller conversation")
    sp.set_defaults(func=cmd_demo)

    sp = sub.add_parser("reset", help="drop all agent tables")
    sp.set_defaults(func=cmd_reset)

    args = p.parse_args(argv)
    cfg = Config.from_env(args.env)
    args.func(cfg, args)


if __name__ == "__main__":
    main()
