"""Personal access tokens and the OAuth 2.1 authorization server, on the admin database.

The admin database (``users_db_path``) that also holds the editor users stores the
tokens of this application:

* **Personal access tokens** (the ``tokens`` table): a user can create one from the
  Tokens page, give it an optional expiry, and delete it again. The secret is shown
  once, at creation; only its hash is stored. Such a token can authenticate MCP calls
  (and any requesting application) as that user, as a bearer token.

* **The OAuth authorization server** (``oauth_clients``, ``oauth_codes`` and
  ``oauth_tokens``): the interactive flow of OAuth 2.1 (RFC 7591 dynamic client
  registration, the authorization-code grant, refresh token rotation) so that AI
  clients like Claude Desktop can log a user in through the browser. The access tokens
  it issues are also bearer tokens for the MCP calls.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode

from mcp.server.auth.provider import OAuthClientInformationFull
from pydantic import AnyUrl

from .config import Settings

log = logging.getLogger("shmarql.tokens")

# OAuth access tokens live 1 hour; refresh tokens 30 days, like the site login.
ACCESS_TOKEN_SECONDS = 3600
REFRESH_TOKEN_SECONDS = 30 * 24 * 3600
# Authorization codes are single-use and last 10 minutes.
AUTH_CODE_SECONDS = 600

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS tokens
    (id TEXT PRIMARY KEY, username TEXT, secret_hash TEXT, label TEXT,
     created_at TEXT, expires_at TEXT, last_used_at TEXT);
CREATE INDEX IF NOT EXISTS tokens_username ON tokens (username);
CREATE INDEX IF NOT EXISTS tokens_secret_hash ON tokens (secret_hash);

CREATE TABLE IF NOT EXISTS oauth_clients
    (client_id TEXT PRIMARY KEY, client_secret TEXT, redirect_uris TEXT,
     grant_types TEXT, scopes TEXT, token_endpoint_auth_method TEXT,
     client_name TEXT, created_at TEXT);

CREATE TABLE IF NOT EXISTS oauth_codes
    (code TEXT PRIMARY KEY, client_id TEXT, redirect_uri TEXT, scopes TEXT,
     code_challenge TEXT, username TEXT, expires_at REAL);

CREATE TABLE IF NOT EXISTS oauth_tokens
    (token TEXT PRIMARY KEY, client_id TEXT, username TEXT, kind TEXT,
     scopes TEXT, expires_at REAL, created_at REAL);
CREATE INDEX IF NOT EXISTS oauth_tokens_kind ON oauth_tokens (kind);
"""


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Tokens:
    """The personal access tokens and OAuth records of the admin database."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.path = Path(settings.users_db_path)
        with self._connect() as con:
            con.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=10)
        try:
            with con:
                yield con
        finally:
            con.close()

    # -- personal access tokens ----------------------------------------------------------------
    def create_token(
        self, username: str, label: str | None = None, expires_at: str | None = None
    ) -> tuple[str, str]:
        """Make a personal access token; returns its id and secret (shown once)."""
        token_id = secrets.token_urlsafe(16)
        secret = secrets.token_urlsafe(32)
        with self._connect() as con:
            con.execute(
                "INSERT INTO tokens (id, username, secret_hash, label, created_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (token_id, username, _hash(secret), label, _now(), expires_at),
            )
        return token_id, secret

    def tokens(self, username: str) -> list[dict[str, Any]]:
        """The personal access tokens of a user, without the secret hash."""
        with self._connect() as con:
            rows = con.execute(
                "SELECT id, label, created_at, expires_at, last_used_at FROM tokens "
                "WHERE username = ? ORDER BY created_at DESC",
                (username,),
            ).fetchall()
        keys = ("id", "label", "created_at", "expires_at", "last_used_at")
        return [dict(zip(keys, row)) for row in rows]

    def delete_token(self, username: str, token_id: str) -> bool:
        """Delete a personal access token of this user; whether it existed."""
        with self._connect() as con:
            cur = con.execute(
                "DELETE FROM tokens WHERE id = ? AND username = ?", (token_id, username)
            )
            return cur.rowcount > 0

    def pat_user(self, secret: str) -> str | None:
        """The username a personal access token belongs to, if it is valid and not expired.

        The match is by the hash of the secret, so the stored hash is never compared to
        a plaintext secret.
        """
        with self._connect() as con:
            row = con.execute(
                "SELECT username, expires_at FROM tokens WHERE secret_hash = ?",
                (_hash(secret),),
            ).fetchone()
        if row is None:
            return None
        username, expires_at = row
        if expires_at and expires_at < _now():
            return None
        with self._connect() as con:
            con.execute(
                "UPDATE tokens SET last_used_at = ? WHERE secret_hash = ?",
                (_now(), _hash(secret)),
            )
        return username

    # -- OAuth clients -------------------------------------------------------------------------
    def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT client_id, client_secret, redirect_uris, grant_types, scopes, "
                "token_endpoint_auth_method, client_name FROM oauth_clients "
                "WHERE client_id = ?",
                (client_id,),
            ).fetchone()
        if row is None:
            return None
        client_id, secret, redirect_uris, grant_types, scopes, method, name = row
        return OAuthClientInformationFull(
            client_id=client_id,
            client_secret=secret,
            redirect_uris=[AnyUrl(u) for u in json.loads(redirect_uris or "[]")],
            grant_types=json.loads(grant_types or "[]"),
            scope=scopes,
            token_endpoint_auth_method=method,
            client_name=name,
        )

    def save_client(self, client: OAuthClientInformationFull) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT OR REPLACE INTO oauth_clients "
                "(client_id, client_secret, redirect_uris, grant_types, scopes, "
                "token_endpoint_auth_method, client_name, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    client.client_id,
                    client.client_secret,
                    json.dumps([str(u) for u in client.redirect_uris] if client.redirect_uris else []),
                    json.dumps(client.grant_types),
                    client.scope,
                    client.token_endpoint_auth_method,
                    client.client_name,
                    _now(),
                ),
            )

    # -- authorization codes -------------------------------------------------------------------
    def save_code(
        self,
        code: str,
        client_id: str,
        redirect_uri: str,
        scopes: list[str],
        code_challenge: str | None,
        username: str,
        expires_at: float,
    ) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT INTO oauth_codes (code, client_id, redirect_uri, scopes, "
                "code_challenge, username, expires_at) VALUES (?,?,?,?,?,?,?)",
                (
                    code,
                    client_id,
                    redirect_uri,
                    " ".join(scopes),
                    code_challenge,
                    username,
                    expires_at,
                ),
            )

    def load_code(self, code: str) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT code, client_id, redirect_uri, scopes, code_challenge, username, "
                "expires_at FROM oauth_codes WHERE code = ?",
                (code,),
            ).fetchone()
        if row is None:
            return None
        keys = ("code", "client_id", "redirect_uri", "scopes", "code_challenge", "username", "expires_at")
        return dict(zip(keys, row))

    def delete_code(self, code: str) -> None:
        with self._connect() as con:
            con.execute("DELETE FROM oauth_codes WHERE code = ?", (code,))

    # -- access and refresh tokens --------------------------------------------------------------
    def save_token(
        self,
        kind: str,
        token: str,
        client_id: str,
        username: str,
        scopes: list[str],
        expires_at: float | None,
    ) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT INTO oauth_tokens (token, client_id, username, kind, scopes, "
                "expires_at, created_at) VALUES (?,?,?,?,?,?,?)",
                (token, client_id, username, kind, " ".join(scopes), expires_at, time.time()),
            )

    def load_token(self, token: str) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT token, client_id, username, kind, scopes, expires_at "
                "FROM oauth_tokens WHERE token = ?",
                (token,),
            ).fetchone()
        if row is None:
            return None
        keys = ("token", "client_id", "username", "kind", "scopes", "expires_at")
        return dict(zip(keys, row))

    def delete_token_value(self, token: str) -> None:
        with self._connect() as con:
            con.execute("DELETE FROM oauth_tokens WHERE token = ?", (token,))

    def revoke_pair(self, token: str) -> None:
        """Delete an access or refresh token and its counterpart, when it can be found.

        The counterpart is looked up by the username and client_id, which are shared by
        a token pair.
        """
        with self._connect() as con:
            row = con.execute(
                "SELECT client_id, username FROM oauth_tokens WHERE token = ?", (token,)
            ).fetchone()
            if row:
                client_id, username = row
                con.execute(
                    "DELETE FROM oauth_tokens WHERE client_id = ? AND username = ?",
                    (client_id, username),
                )
            con.execute("DELETE FROM oauth_tokens WHERE token = ?", (token,))

    # -- verification --------------------------------------------------------------------------
    def access_token(self, token: str) -> dict[str, Any] | None:
        """A valid, unexpired access token, or ``None``."""
        record = self.load_token(token)
        if record is None or record["kind"] != "access":
            return None
        if record["expires_at"] is not None and record["expires_at"] < time.time():
            self.delete_token_value(token)
            return None
        return record


def _consent_url(
    client_id: str,
    redirect_uri: str,
    scopes: list[str] | None,
    state: str | None,
    code_challenge: str | None,
) -> str:
    """The URL of the consent page for an authorization request."""
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scopes or []),
            **({"state": state} if state else {}),
            **({"code_challenge": code_challenge} if code_challenge else {}),
        }
    )
    return f"/mcp/oauth/consent?{query}"


def _parse_consent_query(query: str) -> dict[str, str]:
    return dict(parse_qsl(query))
