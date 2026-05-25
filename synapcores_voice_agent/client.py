"""Thin SynapCores REST client — the only place that talks to the database.

Verified surface (exercised live against ghcr.io/synapcores/community:latest):
  * POST /v1/auth/login            -> { data: { access_token } }
  * POST /v1/query/execute         -> { data: { columns, rows, ... } }
        SQL functions used by the brain: EMBED, COSINE_SIMILARITY, VECTOR(384),
        GENERATE  (the bundled, zero-key LLM by default).

The gateway wraps every SUCCESS as {"data": {...}, "meta": {...}} and every
ERROR as {"error": {...}, "meta": {...}}; this client unwraps `.data` for you.

MCP note: the same brain is reachable over MCP at
  ws://<host>/mcp?token=<jwt>
(the `query` tool == this client's .query(); the `execute` tool == .execute()).
We use REST here because it is dependency-light and language-agnostic; see the
README "Plug into your framework" section for the MCP swap.

Named SQL placeholders (:name) are NOT supported by the query planner for the
EMBED/GENERATE call sites we use, so values are inlined via a strict, single-
quote-escaping helper (`sql_str`). Treat all caller text as untrusted and pass
it only through `sql_str`.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Optional


class SynapCoresError(RuntimeError):
    """Raised when the gateway returns an error envelope or a transport fault."""


def sql_str(value: Any) -> str:
    """Render a Python value as a safe single-quoted SQL string literal.

    SynapCores' planner does not accept bound placeholders at the EMBED/GENERATE
    call sites we rely on, so we inline values. Single quotes are doubled (the
    SQL-standard escape) which neutralizes injection through the literal.
    """
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value).replace("'", "''")
    return f"'{text}'"


@dataclass
class SynapCoresClient:
    """Minimal REST brain client.

    Parameters
    ----------
    base_url:
        e.g. http://localhost:8080
    token:
        a bearer JWT (from .login() or supplied directly via env)
    timeout:
        per-request seconds. GENERATE on the bundled CPU model can take ~20s,
        so this defaults high; tune it down when you point at a faster provider.
    """

    base_url: str
    token: Optional[str] = None
    timeout: float = 300.0
    _last_request_id: Optional[str] = field(default=None, repr=False)

    # -- auth ---------------------------------------------------------------
    def login(self, username: str, password: str) -> str:
        """POST /v1/auth/login, store and return the access token."""
        body = {"username": username, "password": password}
        data = self._post("/v1/auth/login", body, authed=False)
        token = data.get("access_token") or data.get("token")
        if not token:
            raise SynapCoresError(f"login returned no access_token: {data!r}")
        self.token = token
        return token

    # -- query --------------------------------------------------------------
    def query(self, sql: str) -> dict[str, Any]:
        """Run SQL/Cypher via /v1/query/execute and return the unwrapped data
        object: {columns, rows, rows_affected, execution_time_ms}."""
        return self._post("/v1/query/execute", {"sql": sql})

    def rows(self, sql: str) -> list[list[Any]]:
        """Convenience: run a query and return just the row matrix."""
        return self.query(sql).get("rows", []) or []

    def scalar(self, sql: str) -> Any:
        """Convenience: run a query and return rows[0][0] (or None)."""
        rows = self.rows(sql)
        if not rows or not rows[0]:
            return None
        return rows[0][0]

    def execute(self, sql: str) -> dict[str, Any]:
        """Alias for write statements (INSERT/UPDATE/CREATE/DROP). Same endpoint
        — named to mirror the MCP `execute` tool for readers coming from there."""
        return self.query(sql)

    # -- transport ----------------------------------------------------------
    def _post(self, path: str, body: dict, authed: bool = True) -> dict[str, Any]:
        url = self.base_url.rstrip("/") + path
        headers = {"Content-Type": "application/json"}
        if authed:
            if not self.token:
                raise SynapCoresError("no token; call login() or set token first")
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:  # 4xx/5xx with a body
            raw = exc.read().decode("utf-8", "replace")
            try:
                err = json.loads(raw).get("error", {})
                msg = err.get("message", raw)
            except json.JSONDecodeError:
                msg = raw
            raise SynapCoresError(f"HTTP {exc.code} on {path}: {msg}") from exc
        except urllib.error.URLError as exc:
            raise SynapCoresError(f"transport error on {path}: {exc.reason}") from exc

        self._last_request_id = (payload.get("meta") or {}).get("request_id")
        if "error" in payload and payload["error"]:
            raise SynapCoresError(f"gateway error on {path}: {payload['error']}")
        # success envelope: {"data": {...}}; be defensive if it's ever flat.
        return payload.get("data", payload)
