# synapcores-voice-agent

> **Talk to the agent in your browser; watch the *database* think.** Web Speech API for the mic + speaker; SynapCores for memory, intent routing, RAG, semantic cache, and generation.

![SynapCores voice console — branded voice agent + live Brain debug sidebar](voice-console-branded.png)

A **real, forkable reference voice agent** where **[SynapCores](https://synapcores.com) is the brain.**

It runs the full voice loop —

```
 STT  ─►  BRAIN (recall caller memory ─► route intent ─► RAG retrieve ─► GENERATE reply)  ─►  TTS
                                                                                   │
                                                                                   └─► write memory back
```

— with **all of the brain (memory, routing, RAG, generation) living in one database**. No
separate vector store, cache service, model server, or graph DB. The audio I/O (STT/TTS) is a
thin, swappable layer; the database-backed brain is the star.

This is **not a cinematic demo** — it's a small Python program you can read, run, and fork. Each
brain component is a line-for-line implementation of one of the certified **voice-agent recipes**
at [synapcores.com/recipes/voice-agents](https://synapcores.com/recipes/voice-agents/).

> **Telephony is out of scope here.** Production telephony (SIP / RTP / full-duplex audio) is
> handed to the separate **rust-sip** work. This reference proves the **DB-backed brain** using a
> file / CLI harness (and a documented mic/speaker swap), so you can verify the loop end-to-end
> without a phone line.

---

## Browser voice console (real-time conversation)

The fastest way to **talk to the agent out loud** — no command-line conversation, just a browser:

```bash
python -m synapcores_voice_agent      # your default browser opens — then just talk
```

That single command starts a small **aiohttp** server (default `http://127.0.0.1:8800`,
`--port` to override) and auto-opens your browser. From there everything happens **in the
browser**:

- a prominent **mic button** captures your speech with the browser's **Web Speech API**
  (`SpeechRecognition`) — push-to-talk;
- each final transcript is sent over a **WebSocket** (`/ws`) to this server, which runs **one
  real `VoiceBrain.handle_turn`** against SynapCores and streams back `thinking → brain → reply`;
- the reply is spoken back with the browser's **`speechSynthesis`**;
- a live **Brain panel** lights up per turn — **caller memory recalled**, **skill routed**
  (name + score + TRIGGER/REPROMPT), **semantic cache** (hit/miss + similarity), **grounding**
  (RAG chunks), and the **answer source** (`cache | rag | reprompt`) — so you can *see* the
  database remembering and reasoning while you speak.

The caller id (default **`sam`**) is stable across turns so memory persists — ask a follow-up and
watch the recall fire ("it remembered me"). A fresh `call_id` is created per page load.

**Requirements:** Chrome or Edge with a microphone (the Web Speech API). In other browsers the
page shows a notice and a **typed input** fallback so it still works (and is testable headlessly).

> The **brain** is SynapCores reached over a **WebSocket**; the **STT/TTS** are the browser's
> built-ins. The self-hosted **Whisper/Piper** engines (`audio.py`, used by the `text`/`file`
> subcommands below) remain the **alternative I/O layer** for offline / no-browser environments.

The server auto-creates the schema and **auto-seeds** the Acme scenario on first launch if the
brain is empty, so the console is ready the moment the page loads.

---

## The brain ↔ recipe map

Every method in [`synapcores_voice_agent/brain.py`](synapcores_voice_agent/brain.py) is one
certified recipe turned into code:

| Brain component | Method(s) | Voice recipe |
|---|---|---|
| **Caller memory** (persist + recall by meaning) | `remember`, `recall_caller_memory`, `log_turn` | [Conversation Memory for a Voice Agent](https://synapcores.com/recipes/voice-agents/conversation-memory-for-a-voice-agent) |
| **Rolling call summary** | `rolling_summary` | [Conversation Memory for a Voice Agent](https://synapcores.com/recipes/voice-agents/conversation-memory-for-a-voice-agent) (Step 6) |
| **Real-time intent → skill routing** | `route_intent` (confidence-gated) | [Real-Time Intent → Skill Routing for a Voice Agent](https://synapcores.com/recipes/voice-agents/real-time-intent-to-skill-routing-for-a-voice-agent) |
| **Voice RAG** (grounded, one-sentence spoken answers) | `retrieve`, `rag_answer` | [Voice-Agent RAG Knowledge Base](https://synapcores.com/recipes/voice-agents/voice-agent-rag-knowledge-base) |
| **Low-latency semantic cache** | `cache_lookup`, `cache_store` | [Low-Latency Semantic Answer Cache for Voice](https://synapcores.com/recipes/voice-agents/low-latency-semantic-answer-cache-for-voice) |
| **The whole support agent** | `handle_turn` | [Build a Voice Support Agent](https://synapcores.com/recipes/voice-agents/build-a-voice-support-agent) |

The brain holds **no state in Python** — `EMBED`, `COSINE_SIMILARITY`, `VECTOR(384)`, and
`GENERATE` do the work inside SynapCores. By default `GENERATE` uses SynapCores' **bundled,
zero-key LLM** (a local Llama-3.2-1B). BYO key is optional (point `query.ai_service` at
OpenAI/Anthropic/Ollama in the gateway config).

---

## The scenario

A **voice support agent for "Acme"** that:

- **remembers returning callers** — "Sam" (`caller-5`) called last week about an export crash,
  prefers quick answers, is on the Pro plan;
- **routes the spoken request** to the right skill (`tech_support`, `billing_help`,
  `account_access`, `order_status`, `speak_to_human`) by meaning;
- **answers from a small knowledge base** in one short, speakable sentence — and **defers** when
  the answer isn't there (no on-call hallucination);
- **caches** common answers so paraphrased repeats skip the LLM.

Scenario content lives in [`synapcores_voice_agent/seed_data.py`](synapcores_voice_agent/seed_data.py) — edit it for your own use case.

---

## Quick start

### 1. Run SynapCores (the brain)

```bash
docker run -d --name synapcores -p 8080:8080 \
  -e AIDB_ACCEPT_LICENSE=1 \
  -e AIDB_JWT_SECRET="$(head -c 32 /dev/urandom | base64)" \
  ghcr.io/synapcores/community:latest

# grab the first-boot admin password from the logs:
docker logs synapcores | grep -A3 "FIRST-BOOT CREDENTIALS"
```

> The bundled `GENERATE` model runs on CPU; a cold call can take ~20s. If you see
> `Operation timeout`, raise `request_timeout` and `[query] default_timeout_ms` in the gateway's
> `gateway.toml` (this repo's `.env` uses a generous client-side `SYNAPCORES_TIMEOUT=300`).

### 2. Configure the agent

```bash
cp .env.example .env
# edit .env: set SYNAPCORES_PASSWORD to the first-boot password (or SYNAPCORES_TOKEN)
```

### 3. Install + run

```bash
pip install -e .            # installs aiohttp for the browser console; see extras for real STT

# DEFAULT — the browser voice console (auto-seeds + opens your browser; then just talk):
python -m synapcores_voice_agent

# --- utility subcommands (the conversation is the browser; these are for setup/headless) ---
python -m synapcores_voice_agent seed       # create schema + load the support scenario
python -m synapcores_voice_agent reset      # drop all agent tables

# text-as-voice (skips STT; runs the brain; speaks the reply via TTS):
python -m synapcores_voice_agent text "the app keeps crashing when I export" --caller caller-5

# scripted returning-caller conversation (recall → route → RAG → deferral → summary):
python -m synapcores_voice_agent demo

# audio-in file → STT → brain → TTS → audio-out file:
python -m synapcores_voice_agent file examples/sam_call.wav -o out/reply.wav --caller caller-5
```

Each command prints exactly which path it took (recall, route+score, cache hit/miss, grounding,
reply source) and whether the audio was **REAL** or a **STUB**, so verification is honest by
default.

---

## How the audio harness works (no mic/speaker needed)

Because many dev boxes (and CI) have no microphone or speaker, the reference loop is a **file /
CLI harness**:

- **STT** (`synapcores_voice_agent/audio.py`):
  - `WhisperSTT` — real, local speech-to-text via `openai-whisper`.
  - `MockSTT` — no audio: reads a `.txt` as the "transcript" (clearly marked not-real-audio).
- **TTS**:
  - `PiperTTS` — real, local WAV via the `piper` CLI + an `.onnx` voice model.
  - `EspeakTTS` — real, zero-config WAV via `espeak-ng` (fallback).
  - `MockTTS` — no audio: writes the reply text to a `.txt` (clearly marked not-real-audio).

The harness auto-picks the best **available** engine and tells you which one it used. `text` mode
proves the brain even with zero audio engines installed.

### Optional real STT/TTS

```bash
pip install -e ".[stt]"                  # real Whisper STT
sudo apt-get install -y espeak-ng        # zero-config TTS fallback
# or piper: download a voice from https://github.com/rhasspy/piper/releases and set
#   VOICE_TTS_PIPER_VOICE=/path/to/en_US-amy-medium.onnx   in .env
```

---

## Swap in real STT/TTS / telephony

The audio layer is two tiny interfaces (`STT`, `TTS` in `audio.py`). To go from files to live
audio you change **only** the adapters, never the brain:

- **Live mic/speaker:** write a `MicSTT` that captures from `sounddevice`/`pyaudio` and a
  `SpeakerTTS` that plays the synthesized WAV — implement `.available()` / `.transcribe()` /
  `.synthesize()` and pass them to `pick_stt` / `pick_tts`.
- **Cloud STT/TTS:** wrap Deepgram/AssemblyAI (STT) or ElevenLabs/Azure (TTS) behind the same
  two methods.
- **Telephony (SIP/RTP/full-duplex):** **out of scope for this repo** — handled by the separate
  **rust-sip** project. That layer captures/streams audio and per turn calls
  `VoiceBrain.handle_turn(caller_id, call_id, transcript)` exactly like this harness does. The
  brain is identical whether the transport is a file, a browser widget, or a phone line.

---

## Plug into your framework (the brain is framework-free)

The brain is just SQL over REST or MCP, so it drops into any voice runtime (Vapi, LiveKit Agents,
Pipecat, Twilio, Retell) or agent framework:

- **REST / SDK** — `POST /v1/query/execute` (used here via the stdlib in
  [`client.py`](synapcores_voice_agent/client.py)), or `@synapcores/sdk` `client.executeQuery(...)`
  in Node. Per turn: recall → route → cache/RAG → reply.
- **MCP (native, on by default)** — point your runtime's MCP client at
  `ws://<host>/mcp?token=<jwt>` (JWT from one `POST /v1/auth/login`). The `query` tool runs
  recall/route/RAG; the `execute` tool writes memory and cache entries. See
  [`examples/mcp_shim.py`](examples/mcp_shim.py) — the same `VoiceBrain`, different transport.

**The database is the brain; the framework (and the voice stack) is swappable.**

---

## Tests

```bash
# offline brain unit tests (no DB needed — fake client):
python tests/test_brain.py          # or: pytest

# live end-to-end against a running container (store → recall → route → RAG → GENERATE):
python scripts/verify_e2e.py
```

---

## Project layout

```
synapcores_voice_agent/
  client.py      REST client for SynapCores (auth + query) — the only DB touchpoint
  brain.py       VoiceBrain — every method is one certified voice recipe
  web.py         aiohttp server: serves the UI + the /ws WebSocket turn flow
  audio.py       pluggable STT/TTS interfaces + Whisper/Piper/espeak/Mock engines
  config.py      .env-driven config (with a minimal built-in .env loader)
  seed_data.py   the Acme support scenario (skills, KB, cache, caller memory)
  __main__.py    launcher (default = browser console) + seed | reset | text | file | demo
web/
  index.html     the dark voice console (mic, transcript, live Brain panel)
  app.js         Web Speech API STT/TTS + WebSocket turn flow + Brain animation
  style.css      console styling
examples/
  mcp_shim.py    the same brain reached over MCP instead of REST
scripts/
  verify_e2e.py  live end-to-end brain verification
tests/
  test_brain.py  offline unit tests (fake client)
```

## License

MIT — see [LICENSE](LICENSE).
