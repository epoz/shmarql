"""Tests for the OAuth 2.1 authorization server and the Tokens page feature."""

from __future__ import annotations

import base64
import hashlib
import warnings
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from fastmcp.server import FastMCP

from shmarql.auth import create_access_token, create_user
from shmarql.config import Settings
from shmarql.main import create_app
from shmarql.profiles import ProfileRegistry
from shmarql.tokens import Tokens

warnings.filterwarnings("ignore")


def _s256(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def _app(tmp_path: Path, scope: str = "shmarql") -> tuple[Settings, object]:
    """An app with an admin user database and the OAuth feature enabled."""
    db = tmp_path / "users.sqlite"
    settings = Settings(
        _env_file=None,
        site_title="Test Site",
        site_uri="https://example.org",
        secret_key="test-secret",
        users_db_path=db,
        oauth_scope=scope,
        docs_path=tmp_path / "docs",
        profiles_path=tmp_path / "missing.yaml",
    )
    create_user("member@example.org", "secret", db, name="Member")
    registry = ProfileRegistry.from_data(
        {
            "default": "main",
            "profiles": [{"name": "main", "title": "Main", "endpoint": "http://t.test/sparql"}],
        }
    )
    app = create_app(settings=settings, registry=registry)
    # A project mounts its own MCP tools, protected by the OAuth tokens.
    child = FastMCP("test")
    tools = []

    @child.tool
    def hello(name: str = "world") -> str:
        tools.append(name)
        return f"hello {name}"

    mcp = app.mcp(auth=app.state.shmarql.oauth)
    mcp.mount(child)
    return settings, app


def _member_cookie(client, db: Path) -> str:
    """Log the member user in and return the ``access_token`` cookie value."""
    r = client.post("/token", data={"username": "member@example.org", "password": "secret"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _mcp_call(client, token, method="initialize"):
    return client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        },
        headers={"Authorization": f"Bearer {token}"},
    ).text


def _register_client(client, redirect_uri, scope="shmarql"):
    response = client.post(
        "/mcp/oauth/client/register",
        json={"redirect_uris": [redirect_uri], "client_name": "TestApp", "scope": scope},
    )
    assert response.status_code in (200, 201), response.text
    body = response.json()
    assert body["client_id"] and body["client_secret"]
    return body["client_id"], body["client_secret"]


# -- Tokens page -------------------------------------------------------------------------------
def test_tokens_page_requires_login(tmp_path):
    _settings, app = _app(tmp_path)
    with TestClient(app, follow_redirects=False) as client:
        assert client.get("/tokens").status_code == 303


def test_generate_list_delete_token(tmp_path):
    _settings, app = _app(tmp_path)
    with TestClient(app, follow_redirects=False) as client:
        cookie = _member_cookie(client, tmp_path / "users.sqlite")
        headers = {"Authorization": "Bearer " + cookie}

        response = client.post("/tokens/generate", data={"label": "Claude", "expiry_days": "30"}, headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["secret"] and body["label"] == "Claude" and body["expires_at"]

        page = client.get("/tokens", headers=headers)
        assert "<td>Claude</td>" in page.text and body["secret"][:6] not in page.text
        token_id = body["id"]
        assert client.post(f"/tokens/{token_id}/delete", headers=headers).status_code == 303
        assert "<td>Claude</td>" not in client.get("/tokens", headers=headers).text


def test_generate_token_bad_expiry(tmp_path):
    _settings, app = _app(tmp_path)
    with TestClient(app) as client:
        cookie = _member_cookie(client, tmp_path / "users.sqlite")
        assert client.post(
            "/tokens/generate", data={"expiry_days": "banana"}, headers={"Authorization": "Bearer " + cookie}
        ).status_code == 400


# -- Metadata and registration -----------------------------------------------------------------
def test_oauth_metadata(tmp_path):
    _settings, app = _app(tmp_path)
    with TestClient(app) as client:
        response = client.get("/.well-known/oauth-authorization-server")
        assert response.status_code == 200
        body = response.json()
        assert body["issuer"].rstrip("/") == "https://example.org"
        assert body["authorization_endpoint"].endswith("/mcp/oauth/authorize")
        assert body["token_endpoint"].endswith("/mcp/oauth/token")
        assert body["registration_endpoint"].endswith("/mcp/oauth/client/register")
        assert "shmarql" in body["scopes_supported"]


def test_oauth_register_rejects_bad_scope(tmp_path):
    _settings, app = _app(tmp_path)
    with TestClient(app) as client:
        response = client.post(
            "/mcp/oauth/client/register",
            json={"redirect_uris": ["http://localhost:8080/cb"], "scope": "not_a_scope"},
        )
        assert response.status_code == 400


# -- Authorization-code flow -------------------------------------------------------------------
def test_full_oauth_flow(tmp_path):
    _settings, app = _app(tmp_path)
    with TestClient(app, follow_redirects=False) as client:
        db = tmp_path / "users.sqlite"
        cookie = _member_cookie(client, db)
        verifier = "random-verifier-value"
        challenge = _s256(verifier)
        redirect_uri = "http://localhost:8080/cb"

        client_id, client_secret = _register_client(client, redirect_uri)

        # 1. Authorization request -> consent page (302)
        authorize = client.get(
            "/mcp/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "scope": "shmarql",
                "state": "xyz",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
        )
        assert authorize.status_code == 302
        consent_url = authorize.headers["location"]
        assert "/mcp/oauth/consent" in consent_url

        # 2. Consent page: approve
        page = client.get(consent_url, headers={"Authorization": "Bearer " + cookie})
        assert "TestApp" in page.text
        approve = client.post(
            "/mcp/oauth/consent",
            data={
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "scope": "shmarql",
                "state": "xyz",
                "code_challenge": challenge,
                "decision": "approve",
            },
            headers={"Authorization": "Bearer " + cookie},
        )
        assert approve.status_code == 302
        loc = approve.headers["location"]
        assert loc.startswith(redirect_uri)
        query = parse_qs(urlparse(loc).query)
        code = query["code"][0]
        assert query["state"][0] == "xyz"

        # 3. Token exchange
        token = client.post(
            "/mcp/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
                "code_verifier": verifier,
            },
        )
        assert token.status_code == 200, token.text
        tokens = token.json()
        assert tokens["token_type"] == "Bearer" and tokens["access_token"]
        access = tokens["access_token"]
        refresh = tokens["refresh_token"]

        # 4. The access token unlocks the mounted MCP endpoint
        assert "protocolVersion" in _mcp_call(client, access)
        assert "hello" in _mcp_call(client, access, method="tools/list")

        # 5. Refresh-token rotation
        refreshed = client.post(
            "/mcp/oauth/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh,
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        assert refreshed.status_code == 200, refreshed.text
        new_access = refreshed.json()["access_token"]
        new_refresh = refreshed.json()["refresh_token"]
        assert new_access != access
        assert "protocolVersion" in _mcp_call(client, new_access)

        # 6. The old refresh token is revoked (rotation)
        reused = client.post(
            "/mcp/oauth/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh,
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        assert reused.status_code in (400, 401)

        # 7. Revocation
        revoke = client.post(
            "/mcp/oauth/revoke",
            data={
                "token": new_refresh,
                "token_type_hint": "refresh_token",
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        assert revoke.status_code == 200


def test_oauth_deny(tmp_path):
    _settings, app = _app(tmp_path)
    with TestClient(app, follow_redirects=False) as client:
        cookie = _member_cookie(client, tmp_path / "users.sqlite")
        redirect_uri = "http://localhost:8080/cb"
        client_id, _ = _register_client(client, redirect_uri)
        authorize = client.get(
            "/mcp/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "scope": "shmarql",
                "state": "abc",
            },
        )
        consent_url = authorize.headers["location"]
        deny = client.post(
            "/mcp/oauth/consent",
            data={
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "scope": "shmarql",
                "state": "abc",
                "code_challenge": "",
                "decision": "deny",
            },
            headers={"Authorization": "Bearer " + cookie},
        )
        assert deny.status_code == 302
        loc = deny.headers["location"]
        assert "error=access_denied" in loc and "state=abc" in loc


# -- Personal access tokens authenticate the MCP endpoint -------------------------------------
def test_mcp_needs_a_token(tmp_path):
    _settings, app = _app(tmp_path)
    with TestClient(app) as client:
        assert "protocolVersion" not in _mcp_call(client, "")
        assert "protocolVersion" not in _mcp_call(client, "bogus")


def test_mcp_accepts_personal_access_token(tmp_path):
    _settings, app = _app(tmp_path)
    with TestClient(app) as client:
        cookie = _member_cookie(client, tmp_path / "users.sqlite")
        _, secret = app.state.shmarql.tokens.create_token("member@example.org", "Claude")
        assert "protocolVersion" in _mcp_call(client, secret)
        assert "hello" in _mcp_call(client, secret, method="tools/list")


def test_mcp_rejects_expired_token(tmp_path):
    _settings, app = _app(tmp_path)
    with TestClient(app) as client:
        from datetime import datetime, timedelta, timezone

        expired = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
        _, secret = app.state.shmarql.tokens.create_token("member@example.org", "expired", expired)
        assert "protocolVersion" not in _mcp_call(client, secret)
