"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .auth import has_editor_users
from .cache import RedisCache
from .config import Settings, get_settings
from .docs_site import DocsSite
from .entity.settings import DisplaySettings
from .lodeon import StoryRenderer
from .markdown_render import MarkdownRenderer
from .notebook_render import NotebookRenderer
from .oauth import ShmarqlOAuthProvider, create_oauth_router
from .shortcodes import ShortcodeRegistry
from .profiles import ProfileRegistry
from .routes import auth, lodeon_api, lodeon_editor, pages, sparql, tokens as tokens_page
from .sparql_client import SparqlClient
from .tokens import Tokens
from .web import EDITOR_DIR, STATIC_DIR, AppState, create_templates

log = logging.getLogger("shmarql")


def create_app(
    settings: Settings | None = None,
    registry: ProfileRegistry | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Build the application.

    ``registry`` and ``transport`` are injectable for tests; by default the profiles
    are read from ``settings.profiles_path`` and real HTTP is used.
    """
    settings = settings or get_settings()
    # The ENDPOINT setting overrides the default profile (the ``default:`` entry of the
    # profiles YAML file) when set; the YAML default applies otherwise.
    default_ref = settings.endpoint
    if registry is None:
        registry = ProfileRegistry.from_yaml(settings.profiles_path, default_ref)
    elif default_ref:
        registry = ProfileRegistry(list(registry), default_ref, display=registry.display)
    http = httpx.AsyncClient(transport=transport)
    # Redis cache for SPARQL query results; disabled when REDIS_HOST is not set.
    entity_cache = (
        RedisCache(f"redis://{settings.redis_host}", ttl=settings.cache_ttl)
        if settings.redis_host
        else None
    )
    client = SparqlClient(
        timeout=settings.sparql_timeout,
        user_agent=settings.sparql_user_agent,
        transport=transport,
        cache=entity_cache,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await client.aclose()
        await http.aclose()
        if entity_cache is not None:
            await entity_cache.close()

    app = FastAPI(
        title=settings.site_title,
        version=__version__,
        debug=settings.debug,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    shortcodes = ShortcodeRegistry.from_yaml(settings.shortcodes_path)
    markdown_renderer = MarkdownRenderer(
        StoryRenderer(settings.lodeon_config_path), shortcodes=shortcodes
    )
    # The token store and the OAuth authorization server / MCP token verifier, on the
    # admin database (``users_db_path``). Projects protect their MCP tools with the
    # ``oauth`` provider: ``mcp = app.mcp(auth=app.state.shmarql.oauth)``.
    tokens = Tokens(settings)
    oauth_base = settings.oauth_base_url or settings.site_uri or f"http://{settings.host}:{settings.port}"
    oauth = ShmarqlOAuthProvider(tokens, oauth_base, scope=settings.oauth_scope)
    app.state.shmarql = AppState(
        settings=settings,
        registry=registry,
        client=client,
        docs=DocsSite(settings.docs_path),
        markdown=markdown_renderer,
        notebook=NotebookRenderer(markdown_renderer),
        display=DisplaySettings().merged(registry.display),
        http=http,
        tokens=tokens,
        oauth=oauth,
    )
    app.state.templates = create_templates()

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["*"],
        )

    # LODEON assets: a configured directory replaces the bundled copy.
    if settings.lodeon_assets_path:
        app.mount(
            "/static/lodeon",
            StaticFiles(directory=settings.lodeon_assets_path),
            name="lodeon_assets",
        )
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    app.include_router(sparql.router)
    app.include_router(lodeon_api.router)
    if settings.lodeon_editor_enabled:
        # /lodeon/ itself is rendered in the site template by lodeon_editor.editor_page.
        app.include_router(lodeon_editor.router)
        # The authentication API (login, access token endpoint) is kept separate
        # from the editor pages themselves, but ships with the editor feature.
        app.include_router(auth.router)
        app.add_api_route("/lodeon", _editor_redirect, methods=["GET"], include_in_schema=False)
        if (EDITOR_DIR / "index.html").is_file():
            app.mount("/lodeon", StaticFiles(directory=EDITOR_DIR), name="lodeon_editor")
        else:
            log.warning("LODEON editor is not built (run `npm run build` in editor/)")
        if not has_editor_users(settings):
            log.info("LODEON editor: add editor users to enable publishing stories")
    app.include_router(pages.router)
    # The Tokens page and the OAuth authorization server, before the docs catch-all.
    if settings.oauth_enabled:
        app.include_router(tokens_page.router)
        app.include_router(create_oauth_router(oauth, oauth_base))
    # The documentation catch-all must come last.
    app.add_api_route("/", pages.docs_page, methods=["GET"], include_in_schema=False)
    app.add_api_route("/{path:path}", pages.docs_page, methods=["GET"], include_in_schema=False)

    log.info(
        "%s ready: %d profile(s), default=%s, docs=%s",
        settings.site_title,
        len(registry),
        registry.default.name if registry.default else None,
        settings.docs_path,
    )
    return app


async def _editor_redirect() -> RedirectResponse:
    return RedirectResponse("/lodeon/", status_code=307)


def app_factory() -> FastAPI:
    """Entry point for ``uvicorn --factory shmarql.main:app_factory``."""
    return create_app()
