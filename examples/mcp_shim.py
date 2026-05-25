"""MCP shim sketch — the same brain, reached over MCP instead of REST.

SynapCores exposes a native MCP endpoint at:
    ws://<host>/mcp?token=<jwt>
with two tools that map 1:1 onto this agent's client:
    query   ->  SynapCoresClient.query()     (recall / route / cache / RAG)
    execute ->  SynapCoresClient.execute()    (write memory / cache entries)

So any MCP-speaking runtime (Claude, an MCP-aware framework, a custom client)
can drive the EXACT same VoiceBrain just by swapping the transport. This file
shows the contract; wire it to your MCP client of choice. It is intentionally a
sketch (no extra deps) — the REST path in the rest of the repo is the runnable
reference.
"""

from __future__ import annotations

from synapcores_voice_agent.brain import VoiceBrain


class McpBrainClient:
    """A SynapCoresClient-shaped object backed by an MCP session.

    Implement `_call_tool(tool, args)` against your MCP client library; the
    method surface below is everything VoiceBrain needs, so you can pass an
    instance of this straight into VoiceBrain(...).
    """

    def __init__(self, mcp_session) -> None:
        # mcp_session is your connected client for ws://<host>/mcp?token=<jwt>
        self.mcp = mcp_session

    def _call_tool(self, tool: str, sql: str) -> dict:
        # Pseudocode — replace with your MCP client's call:
        #   result = self.mcp.call_tool(tool, {"sql": sql})
        #   return result["data"]  # {columns, rows, ...}
        raise NotImplementedError("wire this to your MCP client (call_tool)")

    def query(self, sql: str) -> dict:
        return self._call_tool("query", sql)

    def execute(self, sql: str) -> dict:
        return self._call_tool("execute", sql)

    def rows(self, sql: str):
        return self.query(sql).get("rows", []) or []

    def scalar(self, sql: str):
        rows = self.rows(sql)
        return rows[0][0] if rows and rows[0] else None


def make_brain_over_mcp(mcp_session) -> VoiceBrain:
    return VoiceBrain(McpBrainClient(mcp_session))
