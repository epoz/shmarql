"""The OAuth 2.1 authorization server (flow option 1), served as FastAPI routes.

Interactive MCP clients (Claude Desktop, ...) connect like this:

1. They read ``/.well-known/oauth-authorization-server``, the RFC 8414 metadata.
2. They register as a client (RFC 7591) at ``/mcp/oauth/client/register``.
3. They send the user to ``/mcp/oauth/authorize``, which redirects to the consent
   page; there the user logs in (or is already logged in) and approves.
4. They exchange the authorization code (with the PKCE verifier) at
   ``/mcp/oauth/token`` for an access token and a refresh token.
5. They call the MCP tools with ``Authorization: Bearer <access token>``; the
   mounted MCP server verifies it against the same token store.

The endpoints live under ``/mcp/oauth/...`` (and the metadata at the root) rather
than FastMCP's usual root ``/token``, which is already the site's OAuth2 password
login endpoint. The MCP server itself is protected by a plain token verifier that
accepts both the OAuth access tokens and the personal access tokens a user makes on
the Tokens page. A project mounts its own MCP tools with ``app.mcp(auth=provider)``
where ``provider`` is the instance this module creates and stores in the app state.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from fastmcp.server.auth.auth import TokenVerifier
from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.metadata import MetadataHandler, OAuthMetadata
from mcp.server.auth.handlers.register import RegistrationHandler
from mcp.server.auth.handlers.revoke import RevocationHandler
from mcp.server.auth.handlers.token import ClientAuthenticator, TokenHandler
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    OAuthClientInformationFull,
    OAuthToken,
    RefreshToken,
)
from mcp.server.auth.routes import ClientRegistrationOptions
from pydantic import AnyHttpUrl

from .tokens import (
    AUTH_CODE_SECONDS,
    ACCESS_TOKEN_SECONDS,
    REFRESH_TOKEN_SECONDS,
    Tokens,
    _consent_url,
)
from .web import current_user, render

log = logging.getLogger("shmarql.oauth")

# Default scope; projects pass their own via ``settings.oauth_scope``.
DEFAULT_SCOPE = "shmarql"


class ShmarqlOAuthProvider(TokenVerifier):
    """The OAuth authorization server and the MCP token verifier, one store.

    It is an :class:`AuthProvider` (a :class:`TokenVerifier`) so it can be passed as
    ``auth=`` to ``app.mcp()``: FastMCP protects the MCP endpoint with its
    ``verify_token``. The authorization-server endpoints are served separately by
    :func:`create_oauth_router`, bound to the same store.
    """

    def __init__(self, tokens: Tokens, base_url: str, scope: str = DEFAULT_SCOPE):
        super().__init__(base_url=base_url, required_scopes=[scope])
        self.tokens = tokens
        self.base_url = base_url.rstrip("/")
        self.scope = scope

    # -- RFC 7591 client registration ----------------------------------------------------------
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return await asyncio.to_thread(self.tokens.get_client, client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        await asyncio.to_thread(self.tokens.save_client, client_info)

    # -- authorization -------------------------------------------------------------------------
    async def authorize(self, client: OAuthClientInformationFull, params: Any) -> str:
        """Send the user to the consent page, which logs them in and issues the code."""
        return _consent_url(
            client.client_id,
            str(params.redirect_uri),
            params.scopes,
            params.state,
            params.code_challenge,
        )

    def approve(
        self, client_id: str, redirect_uri: str, scopes: list[str], state: str | None,
        code_challenge: str | None, username: str,
    ) -> str:
        """Issue an authorization code and return where to send the user now."""
        code = secrets.token_urlsafe(32)
        self.tokens.save_code(
            code, client_id, redirect_uri, scopes, code_challenge, username,
            time.time() + AUTH_CODE_SECONDS,
        )
        from urllib.parse import urlencode
        return f"{redirect_uri}?{urlencode({k: v for k, v in [('code', code), *((('state', state),) if state else ())]})}"

    def deny(self, redirect_uri: str, state: str | None) -> str:
        from urllib.parse import urlencode
        fields = {"error": "access_denied", "error_description": "The user denied the request"}
        if state:
            fields["state"] = state
        return f"{redirect_uri}?{urlencode(fields)}"

    # -- codes and tokens ----------------------------------------------------------------------
    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        record = await asyncio.to_thread(self.tokens.load_code, authorization_code)
        if record is None or record["client_id"] != client.client_id:
            return None
        if record["expires_at"] < time.time():
            await asyncio.to_thread(self.tokens.delete_code, authorization_code)
            return None
        return AuthorizationCode(
            code=record["code"],
            client_id=record["client_id"],
            scopes=record["scopes"].split(),
            expires_at=int(record["expires_at"]),
            code_challenge=record["code_challenge"],
            redirect_uri=record["redirect_uri"],
            redirect_uri_provided_explicitly=True,
            subject=record["username"],
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        await asyncio.to_thread(self.tokens.delete_code, authorization_code.code)
        return await self._issue(client.client_id, authorization_code.subject, authorization_code.scopes)

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        record = await asyncio.to_thread(self.tokens.load_token, refresh_token)
        if record is None or record["kind"] != "refresh" or record["client_id"] != client.client_id:
            return None
        if record["expires_at"] is not None and record["expires_at"] < time.time():
            await asyncio.to_thread(self.tokens.delete_token_value, refresh_token)
            return None
        return RefreshToken(
            token=record["token"],
            client_id=record["client_id"],
            scopes=record["scopes"].split(),
            expires_at=int(record["expires_at"]),
            subject=record["username"],
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        # Rotate: the old pair is revoked, a fresh pair is issued.
        await asyncio.to_thread(self.tokens.revoke_pair, refresh_token.token)
        return await self._issue(client.client_id, refresh_token.subject, scopes)

    async def _issue(self, client_id: str, username: str, scopes: list[str]) -> OAuthToken:
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(32)
        await asyncio.to_thread(
            self.tokens.save_token, "access", access, client_id, username, scopes,
            time.time() + ACCESS_TOKEN_SECONDS,
        )
        await asyncio.to_thread(
            self.tokens.save_token, "refresh", refresh, client_id, username, scopes,
            time.time() + REFRESH_TOKEN_SECONDS,
        )
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=ACCESS_TOKEN_SECONDS,
            refresh_token=refresh,
            scope=" ".join(scopes),
        )

    # -- verification (the TokenVerifier protocol) ----------------------------------------------
    async def load_access_token(self, token: str) -> AccessToken | None:
        record = await asyncio.to_thread(self.tokens.access_token, token)
        if record is None:
            return None
        return AccessToken(
            token=record["token"],
            client_id=record["client_id"],
            scopes=record["scopes"].split(),
            expires_at=int(record["expires_at"]),
            subject=record["username"],
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        # First the OAuth access tokens, then the personal access tokens.
        oauth = await self.load_access_token(token)
        if oauth is not None:
            return oauth
        username = await asyncio.to_thread(self.tokens.pat_user, token)
        if username is None:
            return None
        return AccessToken(token=token, client_id="", scopes=[self.scope], subject=username)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        await asyncio.to_thread(self.tokens.revoke_pair, token.token)


def build_metadata(base_url: str, scope: str = DEFAULT_SCOPE) -> OAuthMetadata:
    """The RFC 8414 metadata, pointing at the endpoints this module serves."""
    root = base_url.rstrip("/")
    return OAuthMetadata(
        issuer=AnyHttpUrl(root),
        authorization_endpoint=AnyHttpUrl(f"{root}/mcp/oauth/authorize"),
        token_endpoint=AnyHttpUrl(f"{root}/mcp/oauth/token"),
        registration_endpoint=AnyHttpUrl(f"{root}/mcp/oauth/client/register"),
        scopes_supported=[scope],
        response_types_supported=["code"],
        grant_types_supported=["authorization_code", "refresh_token"],
        token_endpoint_auth_methods_supported=["client_secret_post", "client_secret_basic", "none"],
        code_challenge_methods_supported=["S256"],
    )


def create_oauth_router(provider: ShmarqlOAuthProvider, base_url: str) -> APIRouter:
    """A router with the OAuth endpoints, bound to the given provider."""
    router = APIRouter(include_in_schema=False)
    metadata = build_metadata(base_url, provider.scope)
    client_options = ClientRegistrationOptions(
        enabled=True, valid_scopes=[provider.scope], default_scopes=[provider.scope]
    )
    authorize = AuthorizationHandler(provider)
    token = TokenHandler(provider, ClientAuthenticator(provider))
    register = RegistrationHandler(provider, client_options)
    revoke = RevocationHandler(provider, ClientAuthenticator(provider))

    @router.get("/.well-known/oauth-authorization-server")
    async def oauth_metadata(request: Request):
        return await MetadataHandler(metadata).handle(request)

    @router.post("/mcp/oauth/client/register")
    async def oauth_register(request: Request):
        return await register.handle(request)

    @router.get("/mcp/oauth/authorize")
    @router.post("/mcp/oauth/authorize")
    async def oauth_authorize(request: Request):
        return await authorize.handle(request)

    @router.post("/mcp/oauth/token")
    async def oauth_token(request: Request):
        return await token.handle(request)

    @router.post("/mcp/oauth/revoke")
    async def oauth_revoke(request: Request):
        return await revoke.handle(request)

    # The consent page: a normal app page, so the user can log in and approve.
    @router.get("/mcp/oauth/consent")
    async def oauth_consent_page(request: Request):
        query = dict(request.query_params)
        user = current_user(request)
        client = await provider.get_client(query.get("client_id", ""))
        if client is None:
            return RedirectResponse("/", 303)
        if user is None:
            target = str(request.url.path) + (f"?{request.url.query}" if request.url.query else "")
            return RedirectResponse(f"/login?return_url={target}", 303)
        context = {
            "client_name": client.client_name or client.client_id,
            "scopes": query.get("scope", provider.scope).split(),
            "username": user.username,
            "client_id": query.get("client_id", ""),
            "redirect_uri": query.get("redirect_uri", ""),
            "scope": query.get("scope", provider.scope),
            "state": query.get("state", ""),
            "code_challenge": query.get("code_challenge", ""),
        }
        return render(request, "oauth_consent.html", context)

    @router.post("/mcp/oauth/consent")
    async def oauth_consent_decision(request: Request):
        form = dict(await request.form())
        user = current_user(request)
        client = await provider.get_client(str(form.get("client_id", "")))
        if user is None or client is None:
            return RedirectResponse("/", 303)
        redirect_uri = str(form.get("redirect_uri", ""))
        if client.redirect_uris and redirect_uri not in {str(u) for u in client.redirect_uris}:
            return RedirectResponse("/", 303)
        scopes = str(form.get("scope", provider.scope)).split()
        state = form.get("state")
        code_challenge = form.get("code_challenge")
        if str(form.get("decision")) == "approve":
            target = provider.approve(
                client.client_id, redirect_uri, scopes, state, code_challenge, user.username
            )
        else:
            target = provider.deny(redirect_uri, state)
        return RedirectResponse(target, 302)

    return router
