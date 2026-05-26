"""VoiceBrain — SynapCores IS the brain.

Every method here is one of the certified voice recipes turned into code. The
brain holds NO state in Python; all memory, routing, RAG, and generation live in
the database. The audio layer (STT/TTS) and any framework wrap this; swap them
freely — the brain is unchanged.

Recipe map (synapcores.com/recipes/voice-agents/):
  ensure_schema / remember / recall_caller_memory
        <- "Conversation Memory for a Voice Agent"   (turns + recall by meaning)
        <- "Build a Voice Support Agent" Step 1/6      (per-caller memory)
  route_intent
        <- "Real-Time Intent -> Skill Routing for a Voice Agent"
  cache_lookup / cache_store
        <- "Low-Latency Semantic Answer Cache for Voice"
  rag_answer
        <- "Voice-Agent RAG Knowledge Base (ground spoken answers)"
  rolling_summary
        <- "Conversation Memory for a Voice Agent" Step 6

Verified live against ghcr.io/synapcores/community:latest: EMBED,
COSINE_SIMILARITY, VECTOR(384), GENERATE, table-backed recall/route/RAG.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .client import SynapCoresClient, sql_str

# Table names are namespaced so the agent can share a database with other apps.
T_MEMORY = "va_caller_memory"
T_SKILLS = "va_skills"
T_KB = "va_kb"
T_CACHE = "va_cache"
T_TURNS = "va_turns"
T_SUMMARY = "va_summary"


@dataclass
class BrainTurn:
    """The full record of one brain turn — handy for narration/telemetry."""

    caller_id: str
    call_id: str
    utterance: str
    recalled_memory: list[str] = field(default_factory=list)
    skill: Optional[str] = None
    skill_score: float = 0.0
    skill_decision: str = "REPROMPT"
    cache_hit: bool = False
    cache_similarity: float = 0.0
    grounding: list[str] = field(default_factory=list)
    reply: str = ""
    source: str = ""  # "cache" | "rag" | "reprompt"


class VoiceBrain:
    def __init__(self, client: SynapCoresClient, *, route_threshold: float = 0.32,
                 cache_threshold: float = 0.92) -> None:
        # cache_threshold is intentionally HIGH (0.92, matching the engine's
        # ai_cache default). A semantic answer cache must only serve a cached
        # reply when the new question is essentially the SAME question reworded.
        # Lower values (the old 0.55) let merely topic-related questions collide,
        # so a different question gets a stale answer with the LLM skipped —
        # which produces confident-sounding nonsense. Tune up, not down.
        self.db = client
        self.route_threshold = route_threshold
        self.cache_threshold = cache_threshold
        self._embed_dim: Optional[int] = None

    # ------------------------------------------------------------------ #
    # Schema
    # ------------------------------------------------------------------ #
    @property
    def embed_dim(self) -> int:
        """The configured embedding model's dimensionality — probed once, cached.

        Probes ``vector_dims(EMBED(...))`` so the same agent runs on the bundled
        MiniLM (384) or any BYO embedding model (e.g. OpenAI, 1536) with no code
        change — the embedding-agnostic / production path. Falls back to 384 (the
        CE default) if the probe is unavailable.
        """
        if self._embed_dim is None:
            try:
                self._embed_dim = int(self.db.scalar(
                    f"SELECT vector_dims(EMBED({sql_str('probe')})) AS d"))
            except Exception:
                self._embed_dim = 384
        return self._embed_dim

    def ensure_schema(self) -> None:
        """Create the five tables + a turns log. Vector columns are sized to the
        live embedding model (probed via ``self.embed_dim``) so this works on the
        bundled MiniLM (384) or any BYO embedding model (e.g. OpenAI, 1536)."""
        dim = self.embed_dim
        self.db.execute(f"""
            CREATE TABLE IF NOT EXISTS {T_MEMORY} (
              memory_id INTEGER PRIMARY KEY,
              caller_id TEXT,
              content   TEXT,
              embedding VECTOR({dim})
            )""")
        self.db.execute(f"""
            CREATE TABLE IF NOT EXISTS {T_SKILLS} (
              skill_id    INTEGER PRIMARY KEY,
              skill_name  TEXT,
              description TEXT,
              embedding   VECTOR({dim})
            )""")
        self.db.execute(f"""
            CREATE TABLE IF NOT EXISTS {T_KB} (
              chunk_id  INTEGER PRIMARY KEY,
              source    TEXT,
              content   TEXT,
              embedding VECTOR({dim})
            )""")
        self.db.execute(f"""
            CREATE TABLE IF NOT EXISTS {T_CACHE} (
              cache_id  INTEGER PRIMARY KEY,
              question  TEXT,
              answer    TEXT,
              hits      INTEGER DEFAULT 0,
              embedding VECTOR({dim})
            )""")
        self.db.execute(f"""
            CREATE TABLE IF NOT EXISTS {T_TURNS} (
              turn_id    INTEGER PRIMARY KEY,
              call_id    TEXT,
              caller_id  TEXT,
              speaker    TEXT,
              transcript TEXT,
              embedding  VECTOR({dim})
            )""")
        self.db.execute(f"""
            CREATE TABLE IF NOT EXISTS {T_SUMMARY} (
              call_id    TEXT PRIMARY KEY,
              summary    TEXT
            )""")

    def reset(self) -> None:
        for t in (T_MEMORY, T_SKILLS, T_KB, T_CACHE, T_TURNS, T_SUMMARY):
            self.db.execute(f"DROP TABLE IF EXISTS {t}")

    # ------------------------------------------------------------------ #
    # Seeding (the support scenario)
    # ------------------------------------------------------------------ #
    def _next_id(self, table: str, col: str) -> int:
        v = self.db.scalar(f"SELECT COALESCE(MAX({col}), 0) FROM {table}")
        return int(v or 0) + 1

    def seed_skills(self, skills: list[tuple[str, str]]) -> None:
        """skills = [(skill_name, description), ...]; embedded on insert.
        Recipe: Real-Time Intent -> Skill Routing, Steps 1-3."""
        nid = self._next_id(T_SKILLS, "skill_id")
        for i, (name, desc) in enumerate(skills):
            self.db.execute(
                f"INSERT INTO {T_SKILLS} (skill_id, skill_name, description, embedding) "
                f"VALUES ({nid + i}, {sql_str(name)}, {sql_str(desc)}, EMBED({sql_str(desc)}))"
            )

    def seed_kb(self, chunks: list[tuple[str, str]]) -> None:
        """chunks = [(source, content), ...]; embedded on insert.
        Recipe: Voice-Agent RAG Knowledge Base, Steps 1-3."""
        nid = self._next_id(T_KB, "chunk_id")
        for i, (source, content) in enumerate(chunks):
            self.db.execute(
                f"INSERT INTO {T_KB} (chunk_id, source, content, embedding) "
                f"VALUES ({nid + i}, {sql_str(source)}, {sql_str(content)}, EMBED({sql_str(content)}))"
            )

    def seed_cache(self, qa: list[tuple[str, str]]) -> None:
        """qa = [(question, answer), ...]; embedded on insert.
        Recipe: Low-Latency Semantic Answer Cache, Steps 1-3."""
        nid = self._next_id(T_CACHE, "cache_id")
        for i, (q, a) in enumerate(qa):
            self.db.execute(
                f"INSERT INTO {T_CACHE} (cache_id, question, answer, hits, embedding) "
                f"VALUES ({nid + i}, {sql_str(q)}, {sql_str(a)}, 0, EMBED({sql_str(q)}))"
            )

    # ------------------------------------------------------------------ #
    # Memory (recipe: Conversation Memory / Build a Voice Support Agent)
    # ------------------------------------------------------------------ #
    def remember(self, caller_id: str, content: str) -> None:
        """Persist a cross-call caller memory, embedded for recall by meaning."""
        nid = self._next_id(T_MEMORY, "memory_id")
        self.db.execute(
            f"INSERT INTO {T_MEMORY} (memory_id, caller_id, content, embedding) "
            f"VALUES ({nid}, {sql_str(caller_id)}, {sql_str(content)}, EMBED({sql_str(content)}))"
        )

    def recall_caller_memory(self, caller_id: str, query: str, limit: int = 3) -> list[str]:
        """Recall this caller's most relevant memories by meaning."""
        rows = self.db.rows(
            f"SELECT content, "
            f"       COSINE_SIMILARITY(embedding, EMBED({sql_str(query)})) AS relevance "
            f"FROM {T_MEMORY} WHERE caller_id = {sql_str(caller_id)} "
            f"ORDER BY relevance DESC LIMIT {int(limit)}"
        )
        return [r[0] for r in rows]

    def log_turn(self, call_id: str, caller_id: str, speaker: str, transcript: str) -> None:
        """Append one transcribed utterance to the in-call turn store."""
        nid = self._next_id(T_TURNS, "turn_id")
        self.db.execute(
            f"INSERT INTO {T_TURNS} (turn_id, call_id, caller_id, speaker, transcript, embedding) "
            f"VALUES ({nid}, {sql_str(call_id)}, {sql_str(caller_id)}, {sql_str(speaker)}, "
            f"{sql_str(transcript)}, EMBED({sql_str(transcript)}))"
        )

    def rolling_summary(self, call_id: str) -> str:
        """Compress the call so far into a 2-sentence summary (one GENERATE).
        Recipe: Conversation Memory, Step 6."""
        transcript = self.db.scalar(
            f"SELECT GROUP_CONCAT(speaker || ': ' || transcript, '\\n') "
            f"FROM {T_TURNS} WHERE call_id = {sql_str(call_id)}"
        ) or ""
        prompt = ("Summarize this support call in 2 sentences (problem, key details, "
                  "urgency): " + transcript)
        summary = self.db.scalar(f"SELECT GENERATE({sql_str(prompt)})") or ""
        # upsert
        self.db.execute(f"DELETE FROM {T_SUMMARY} WHERE call_id = {sql_str(call_id)}")
        self.db.execute(
            f"INSERT INTO {T_SUMMARY} (call_id, summary) "
            f"VALUES ({sql_str(call_id)}, {sql_str(summary)})"
        )
        return summary

    # ------------------------------------------------------------------ #
    # Routing (recipe: Real-Time Intent -> Skill Routing)
    # ------------------------------------------------------------------ #
    def route_intent(self, utterance: str) -> tuple[str, float, str]:
        """Match the utterance to the nearest skill; gate on confidence.
        Returns (skill_name, score, decision)."""
        rows = self.db.rows(
            f"SELECT skill_name, "
            f"       COSINE_SIMILARITY(embedding, EMBED({sql_str(utterance)})) AS match_score "
            f"FROM {T_SKILLS} ORDER BY match_score DESC LIMIT 1"
        )
        if not rows:
            return ("", 0.0, "REPROMPT")
        name, score = rows[0][0], float(rows[0][1])
        decision = "TRIGGER" if score >= self.route_threshold else "REPROMPT"
        return (name, score, decision)

    # ------------------------------------------------------------------ #
    # Semantic cache (recipe: Low-Latency Semantic Answer Cache)
    # ------------------------------------------------------------------ #
    def cache_lookup(self, question: str) -> tuple[Optional[str], float]:
        """Return (answer, similarity) for the best cache match, or (None, sim)
        if below threshold (a miss)."""
        rows = self.db.rows(
            f"SELECT cache_id, answer, "
            f"       COSINE_SIMILARITY(embedding, EMBED({sql_str(question)})) AS similarity "
            f"FROM {T_CACHE} ORDER BY similarity DESC LIMIT 1"
        )
        if not rows:
            return (None, 0.0)
        cache_id, answer, sim = rows[0][0], rows[0][1], float(rows[0][2])
        if sim >= self.cache_threshold:
            # count the hit so cache value is measurable (recipe Step 6)
            self.db.execute(
                f"UPDATE {T_CACHE} SET hits = hits + 1 WHERE cache_id = {int(cache_id)}"
            )
            return (answer, sim)
        return (None, sim)

    def cache_store(self, question: str, answer: str) -> None:
        """Populate the cache on a miss so the next paraphrase hits (Step 7)."""
        nid = self._next_id(T_CACHE, "cache_id")
        self.db.execute(
            f"INSERT INTO {T_CACHE} (cache_id, question, answer, hits, embedding) "
            f"VALUES ({nid}, {sql_str(question)}, {sql_str(answer)}, 0, EMBED({sql_str(question)}))"
        )

    # ------------------------------------------------------------------ #
    # RAG (recipe: Voice-Agent RAG Knowledge Base)
    # ------------------------------------------------------------------ #
    def retrieve(self, question: str, limit: int = 2) -> list[str]:
        rows = self.db.rows(
            f"SELECT content, "
            f"       COSINE_SIMILARITY(embedding, EMBED({sql_str(question)})) AS relevance "
            f"FROM {T_KB} ORDER BY relevance DESC LIMIT {int(limit)}"
        )
        return [r[0] for r in rows]

    def rag_answer(self, question: str, *, caller_context: str = "", limit: int = 2) -> tuple[str, list[str]]:
        """Retrieve grounding chunks, then GENERATE one short spoken sentence
        from ONLY that context (deferring if unknown). Returns (reply, chunks)."""
        chunks = self.retrieve(question, limit=limit)
        context = " ".join(chunks)
        persona = ("Answer in ONE short spoken sentence using ONLY the context; if it is "
                   "not in the context, say you will check and follow up.")
        if caller_context:
            persona += f" Known about the caller: {caller_context}."
        prompt = f"{persona} Context: {context} Caller asked: {question} Spoken answer:"
        reply = (self.db.scalar(f"SELECT GENERATE({sql_str(prompt)})") or "").strip()
        return (reply, chunks)

    # ------------------------------------------------------------------ #
    # The full per-turn loop: recall -> route -> cache/RAG -> remember
    # ------------------------------------------------------------------ #
    def handle_turn(self, caller_id: str, call_id: str, utterance: str) -> BrainTurn:
        """One brain turn. STT feeds `utterance`; the returned `.reply` goes to
        TTS. This is the function any voice runtime (Vapi/LiveKit/Pipecat/SIP)
        calls per turn."""
        turn = BrainTurn(caller_id=caller_id, call_id=call_id, utterance=utterance)

        # 1) log the caller turn + recall who this is
        self.log_turn(call_id, caller_id, "caller", utterance)
        turn.recalled_memory = self.recall_caller_memory(caller_id, utterance, limit=2)

        # 2) route the spoken request to a skill by meaning
        turn.skill, turn.skill_score, turn.skill_decision = self.route_intent(utterance)

        # 3) try the semantic cache first (skip the LLM on a hit)
        cached, sim = self.cache_lookup(utterance)
        turn.cache_similarity = sim
        if cached is not None:
            turn.cache_hit = True
            turn.reply = cached
            turn.source = "cache"
        else:
            # 4) RAG: ground a short spoken answer in the KB
            caller_ctx = "; ".join(turn.recalled_memory)
            reply, chunks = self.rag_answer(utterance, caller_context=caller_ctx)
            turn.reply = reply
            turn.grounding = chunks
            turn.source = "rag"
            # 5) warm the cache so the next *true* paraphrase is instant — but
            #    never cache a deferral ("I'll check and follow up"): caching a
            #    non-answer would then serve it to unrelated future callers.
            deferral = any(p in reply.lower() for p in
                           ("follow up", "check on", "get back to you",
                            "i'll check", "let me check", "i will check"))
            if reply and not deferral:
                self.cache_store(utterance, reply)

        # 6) log the agent turn (so the rolling summary / cross-call memory grows)
        if turn.reply:
            self.log_turn(call_id, caller_id, "agent", turn.reply)
        return turn
