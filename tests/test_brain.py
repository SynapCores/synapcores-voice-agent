"""Offline unit tests for the brain's SQL-generation and turn logic.

These use a FakeClient that records SQL and returns canned rows — they verify
the brain composes the right queries and turn flow WITHOUT a running database.
For a live end-to-end check against a real container, see scripts/verify_e2e.py.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from synapcores_voice_agent.brain import VoiceBrain  # noqa: E402
from synapcores_voice_agent.client import sql_str    # noqa: E402


class FakeClient:
    """Records every SQL string; returns canned rows by pattern match."""

    def __init__(self):
        self.sql_log = []
        self.next_id = 1

    def query(self, sql):
        self.sql_log.append(sql)
        return {"rows": self.rows(sql)}

    def execute(self, sql):
        self.sql_log.append(sql)
        return {"rows": []}

    def rows(self, sql):
        self.sql_log.append(sql)
        if "COALESCE(MAX(" in sql:
            return [[0]]
        if "FROM va_skills" in sql:
            return [["tech_support", 0.71]]
        if "FROM va_cache" in sql and "COSINE_SIMILARITY" in sql:
            # low similarity -> miss, forces RAG
            return [[1, "cached answer", 0.10]]
        if "FROM va_kb" in sql:
            return [["update to v4.2 to fix the export crash"]]
        if "FROM va_caller_memory" in sql:
            return [["Prefers to be called Sam"]]
        return []

    def scalar(self, sql):
        self.sql_log.append(sql)
        if "GENERATE(" in sql:
            return "Update to version 4.2 and the export crash will be fixed."
        if "COALESCE(MAX(" in sql:
            return 0
        return None


def test_sql_str_escapes_quotes():
    assert sql_str("it's") == "'it''s'"
    assert sql_str(None) == "NULL"
    assert sql_str(5) == "5"


def test_route_intent_uses_threshold():
    brain = VoiceBrain(FakeClient(), route_threshold=0.5)
    name, score, decision = brain.route_intent("the app keeps crashing")
    assert name == "tech_support"
    assert score == 0.71
    assert decision == "TRIGGER"

    brain.route_threshold = 0.9
    _, _, decision = brain.route_intent("the app keeps crashing")
    assert decision == "REPROMPT"


def test_cache_miss_falls_through_to_rag():
    fc = FakeClient()
    brain = VoiceBrain(fc, cache_threshold=0.55)
    answer, sim = brain.cache_lookup("how do I fix the crash?")
    assert answer is None          # 0.10 < 0.55 -> miss
    assert sim == 0.10


def test_handle_turn_full_flow():
    fc = FakeClient()
    brain = VoiceBrain(fc)
    turn = brain.handle_turn("caller-5", "call-1", "the app keeps crashing on export")
    assert turn.skill == "tech_support"
    assert turn.cache_hit is False           # miss -> RAG
    assert turn.source == "rag"
    assert "4.2" in turn.reply
    assert turn.recalled_memory == ["Prefers to be called Sam"]
    # caller turn + agent turn were both logged
    assert sum("INSERT INTO va_turns" in s for s in fc.sql_log) >= 2


if __name__ == "__main__":
    # allow `python tests/test_brain.py` without pytest installed
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS {name}")
    print("all brain unit tests passed")
