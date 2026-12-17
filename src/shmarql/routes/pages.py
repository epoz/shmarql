"""HTML pages: the query editor, the entity viewer, the graph browser, and Markdown documentation."""

from __future__ import annotations

import csv
import io
import logging
import re
from collections.abc import Sequence
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.plugins.sparql import prepareQuery

from ..config import Settings
from ..entity.graph_styles import GraphStylesError
from ..entity.i18n import preferred_language
from ..entity.negotiation import negotiate, serialize
from ..entity.neighbourhood import build_neighbourhood, build_predicate_page
from ..entity.settings import DEFAULT_LABEL_PREDICATES
from ..entity.source import EntitySource, ResourceNotFound
from ..entity.uri_utils import shorten_uri
from ..entity.view import build_entity_view
from ..profiles import Profile
from ..sparql_client import RESULTS_JSON, SparqlError
from ..web import AppState, get_state, render
from .auth import authenticated, login_redirect, site_login_required

log = logging.getLogger("shmarql.pages")

router = APIRouter()

DEFAULT_QUERY = "SELECT * WHERE {\n  ?s ?p ?o .\n}\nLIMIT 10\n"

# The positions of a subject-predicate-object triple, as used by the graph browser.
SPO_POSITIONS = ("s", "p", "o")

# Download options for query results: CSV, TSV and the raw SPARQL JSON results; RDF serializations
# for CONSTRUCT queries, as on the /spo graph browser.
RESULTS_DOWNLOAD_FORMATS: tuple[tuple[str, str], ...] = (
    ("csv", "CSV"),
    ("tsv", "TSV"),
    ("json", "JSON"),
)
RDF_DOWNLOAD_FORMATS: tuple[tuple[str, str], ...] = (
    ("turtle", "Turtle"),
    ("json-ld", "JSON-LD"),
    ("xml", "RDF/XML"),
)
_DOWNLOAD_FILENAMES: dict[str, str] = {
    "csv": "sparql-results.csv",
    "tsv": "sparql-results.tsv",
    "json": "sparql-results.json",
    "turtle": "sparql-results.ttl",
    "json-ld": "sparql-results.jsonld",
    "xml": "sparql-results.rdf",
}


def _sparql_term(value: str) -> str | None:
    """Render a user-supplied value as a SPARQL term usable in a FILTER; ``None`` if not expressible."""
    text = value.strip()
    if not text or text.startswith("_:"):
        # Blank node labels are document-scoped, so they cannot be filtered cross-query.
        return None
    if text.startswith('"'):
        # Already a SPARQL literal (with optional language tag or datatype).
        return text
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:", text):
        # A bare word: treat it as a plain string literal.
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if any(ch in text for ch in '<>"{}|^`\\ \n\r\t'):
        return None
    return f"<{text}>"


def _position_filter(var: str, value: str) -> str:
    """The FILTER clause for one position, or ``""`` if the position has no usable filter."""
    text = (value or "").strip()
    if not text:
        return ""
    term = _sparql_term(text)
    if term is None:
        return ""
    return f"FILTER(?{var} = {term})"


def _position_filters(s: str, p: str, o: str) -> list[str]:
    """The FILTER clauses for the provided positions, in ``s``, ``p``, ``o`` order."""
    values: dict[str, str] = {"s": s, "p": p, "o": o}
    clauses = [_position_filter(var, values[var]) for var in SPO_POSITIONS]
    return [clause for clause in clauses if clause]


def render_browse_query(template: str, s: str = "", p: str = "", o: str = "") -> str:
    """Fill the ``{s}``, ``{p}`` and ``{o}`` placeholders of a browse query template with the
    FILTER clause of the corresponding position (nothing if that position is not filtered)."""
    values: dict[str, str] = {"s": s, "p": p, "o": o}
    for var in SPO_POSITIONS:
        template = template.replace("{" + var + "}", _position_filter(var, values[var]))
    return template


def build_spo_query(
    s: str = "", p: str = "", o: str = "", label_predicates: Sequence[str] | None = None
) -> str:
    """Build the browse query: a BGP ``?s ?p ?o`` with one FILTER per provided position, plus
    OPTIONAL joins that fetch the labels of the subject (``?s``) and the object (``?o``) when they
    have one."""
    filters = _position_filters(s, p, o)
    if label_predicates is None:
        label_preds = list(DEFAULT_LABEL_PREDICATES)
    else:
        label_preds = [lp for lp in label_predicates if lp]
    lines = ["SELECT ?s ?p ?o ?label ?s_label", "WHERE {"]
    lines.append("  ?s ?p ?o .")
    lines.extend(f"  {filter_}" for filter_ in filters)
    lines.extend(f"  OPTIONAL {{ ?o <{lp}> ?label }}" for lp in label_preds)
    lines.extend(f"  OPTIONAL {{ ?s <{lp}> ?s_label }}" for lp in label_preds)
    lines.append("}")
    lines.append("LIMIT 999")
    return "\n".join(lines) + "\n"


def _term_key(binding: dict | None) -> tuple[str, str, str]:
    """A hashable identity for one SPARQL term binding: type, value and language."""
    binding = binding or {}
    return (
        str(binding.get("type") or ""),
        str(binding.get("value") or ""),
        str(binding.get("xml:lang") or ""),
    )


def _dedup_terms(rows: list[dict], var: str) -> list[dict]:
    """The bindings of ``var`` across ``rows``, deduplicated by term identity, in order of appearance."""
    seen: set[tuple[str, str, str]] = set()
    out: list[dict] = []
    for row in rows:
        binding = row.get(var)
        if not binding:
            continue
        key = _term_key(binding)
        if key not in seen:
            seen.add(key)
            out.append(binding)
    return out


def _merge_spo_rows(results: dict) -> list[dict]:
    """Collapse browse result rows onto the unique (s, p, o) triples they carry.

    The browse query OPTIONAL-joins one variable per label predicate, so a single (s, p, o) can be
    bound to several labels. The labels are rolled up into a single row that lists them one per line
    in the subject and object columns, instead of repeating the triple once per label.
    """
    bindings = ((results or {}).get("results") or {}).get("bindings") or []
    groups: dict[tuple, list[dict]] = {}
    order: list[tuple] = []
    for row in bindings:
        key = (_term_key(row.get("s")), _term_key(row.get("p")), _term_key(row.get("o")))
        group = groups.setdefault(key, [])
        if not group:
            order.append(key)
        group.append(row)
    rows: list[dict] = []
    for key in order:
        group = groups[key]
        row = dict(group[0])
        # Rows are the cross-product of the subject and object label joins, so each distinct label
        # repeats once per label of the other position; keep them once, in order of first appearance.
        row["labels"] = _dedup_terms(group, "label")
        row["s_labels"] = _dedup_terms(group, "s_label")
        rows.append(row)
    return rows


def _results_graph(results: dict) -> Graph:
    """Collect the ``?s ?p ?o`` triples of a SPARQL SELECT result into an RDF graph."""
    graph = Graph()
    for row in (results.get("results") or {}).get("bindings") or []:
        terms: list = []
        for var in SPO_POSITIONS:
            cell = row.get(var) or {}
            value = cell.get("value")
            if cell.get("type") == "uri":
                terms.append(URIRef(value))
            elif cell.get("type") == "bnode":
                terms.append(BNode(value))
            elif value is not None:
                terms.append(
                    Literal(
                        value,
                        lang=cell.get("xml:lang"),
                        datatype=URIRef(cell["datatype"]) if cell.get("datatype") else None,
                    )
                )
        if len(terms) == len(SPO_POSITIONS) and all(term is not None for term in terms):
            graph.add((terms[0], terms[1], terms[2]))
    return graph


def _bind_namespaces(graph: Graph, namespaces: dict[str, str] | None) -> Graph:
    """Bind the display namespaces on the graph so RDF serializations use their prefixes."""
    for prefix, namespace in (namespaces or {}).items():
        graph.bind(str(prefix), URIRef(str(namespace)), replace=True)
    return graph


def _query_kind(query: str) -> str:
    """Classify a SPARQL query: ``construct``, ``ask`` or ``select`` (the operation to run)."""
    try:
        algebra = prepareQuery(query).algebra
    except Exception:
        # A query that cannot be parsed here fails when it runs anyway; treat it as a select.
        return "select"
    name = str(getattr(algebra, "name", None) or "")
    if name in ("ConstructQuery", "DescribeQuery"):
        return "construct"
    if name == "AskQuery":
        return "ask"
    return "select"


def _download_formats(kind: str) -> tuple[tuple[str, str], ...]:
    """The download options offered for the result of a query of this kind."""
    if kind == "construct":
        # The same options as on the /spo graph browser: serialize the result graph.
        return RDF_DOWNLOAD_FORMATS
    if kind == "ask":
        # An ask only answers a boolean; the raw JSON results carry it.
        return (("json", "JSON"),)
    return RESULTS_DOWNLOAD_FORMATS


def _serialize_query_results(results: dict, fmt: str) -> str:
    """Serialize the bindings of a SPARQL JSON result as CSV or TSV (comma- or tab-separated)."""
    variables = list((results.get("head") or {}).get("vars") or [])
    bindings = ((results.get("results") or {}).get("bindings")) or []
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter="," if fmt == "csv" else "\t", lineterminator="\n")
    writer.writerow(variables)
    for row in bindings:
        writer.writerow(
            [
                "" if not (cell := row.get(var)) else str(cell.get("value") or "")
                for var in variables
            ]
        )
    return buffer.getvalue()


async def _query_download(
    request: Request, query: str, profile: Profile, fmt: str
) -> Response | None:
    """Download the result of ``query`` in the requested format; ``None`` when not offered."""
    state = get_state(request)
    if profile is None:
        return Response("No SPARQL profile configured", status_code=404)
    kind = _query_kind(query)
    offered = {key for key, _name in _download_formats(kind)}
    if fmt not in offered:
        return None
    filename = _DOWNLOAD_FILENAMES[fmt]

    def _download(content: bytes | str, content_type: str) -> Response:
        return Response(
            content,
            media_type=None,
            headers={
                "content-type": content_type,
                "content-disposition": f'attachment; filename="{filename}"',
            },
        )

    if kind == "construct":
        graph = await state.client.construct(profile, query)
        content, content_type = serialize(graph, negotiate(fmt, None))
        return _download(content, content_type)
    if fmt == "json":
        content, content_type = await state.client.select_response(profile, query)
        return _download(content, content_type or f"{RESULTS_JSON}")
    results = await state.client.select(profile, query)
    content = _serialize_query_results(results, fmt)
    content_type = (
        "text/csv; charset=utf-8" if fmt == "csv" else "text/tab-separated-values; charset=utf-8"
    )
    return _download(content, content_type)


async def _ask_entity_exists(state: AppState, iri: str) -> bool:
    """ASK the default profile whether any triple is known about ``iri``."""
    profile = state.registry.default
    if profile is None:
        return False
    query = f"ASK {{ <{iri}> ?p ?o . }}"
    try:
        result = await state.client.select(profile, query)
    except SparqlError as exc:
        log.warning("ASK for %s failed on %s: %s", iri, profile.name, exc)
        return False
    return bool((result or {}).get("boolean") is True)


def _entity_iri(settings: Settings, path: str) -> str | None:
    """The full IRI of the entity requested through a catch-all path, or ``None``.

    The requested path is combined with the configured ``SITE_URI``: a viewer-prefixed path
    (``entity/<iri>``) drops the prefix, an IRI carrying a scheme (``http://…``) is used as-is,
    and anything else is resolved below the site's base URL. The result is the IRI to ask the
    default SPARQL profile about.
    """
    base = settings.site_uri.strip().rstrip("/")
    clean = path.strip().lstrip("/")
    for prefix in ("entity/", "entities/"):
        if clean.startswith(prefix):
            clean = clean[len(prefix) :]
            break
    if not clean or clean == "/":
        return None
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:", clean):
        # The path already is a full IRI (e.g. "/http://example.org/entity/Q42").
        return clean
    if not base:
        return None
    return f"{base}/{clean}"


async def _entity_content_response(request: Request, path: str) -> Response | None:
    """Content negotiation for an entity IRI requested as a documentation catch-all path.

    The path is resolved to an entity IRI (combined with the ``SITE_URI`` setting) and asked
    for in the default profile. When the entity exists, the client's content negotiation is
    honoured: RDF (RDF/XML, Turtle, N-Triples, JSON-LD) is serialized from all triples that
    belong to the entity, and HTML is redirected to the entity page for that IRI.

    Returns ``None`` when the path is not (or not yet) an entity IRI to serve, so the caller can
    fall through to its regular 404 handling.
    """
    state = get_state(request)
    iri = _entity_iri(state.settings, path)
    if iri is None or not await _ask_entity_exists(state, iri):
        return None
    rdf_format = negotiate(request.query_params.get("format"), request.headers.get("accept"))
    if rdf_format is not None:
        source = EntitySource(
            state.client, state.registry.default, state.display_for(state.registry.default)
        )
        try:
            graph = await source.get_rdf_for_uri(iri)
        except (ValueError, ResourceNotFound) as exc:
            log.warning("RDF fetch for %s failed: %s", iri, exc)
            return None
        _bind_namespaces(graph, source.settings.namespaces)
        content, content_type = serialize(graph, rdf_format)
        return Response(content, media_type=None, headers={"content-type": content_type})
    # HTML: hand over to the entity page for this IRI.
    return RedirectResponse("/entity?" + urlencode({"uri": iri}), status_code=302)


# -- Query editor ---------------------------------------------------------------------------
@router.get("/query", name="query_page")
async def query_page(
    request: Request,
    query: str = Query(DEFAULT_QUERY),
    profile: str = Query(""),
    format: str = Query(""),  # noqa: A002 - mirrors ldview's ?format= parameter
):
    if site_login_required(request) and not authenticated(request):
        return login_redirect()
    state = get_state(request)
    selected = state.registry.get(profile) or state.registry.default
    display = state.display_for(selected) if selected is not None else None
    if format:
        # A download of the results of the query: RDF for CONSTRUCT queries, CSV/TSV/JSON for
        # SELECT (the same options as on the /spo graph browser for CONSTRUCT queries).
        download = await _query_download(request, query, selected, format)
        if download is not None:
            return download
    return render(
        request,
        "query.html",
        {
            "query": query,
            "profiles": state.registry.public_list(),
            "selected": selected.public_dict(selected is state.registry.default)
            if selected
            else None,
            "namespaces": display.namespaces if display else {},
        },
    )


# -- Entity viewer --------------------------------------------------------------------------
@router.get("/entity", name="entity")
async def entity_page(
    request: Request,
    uri: str = Query(""),
    profile: str = Query(""),
    view: str = Query(""),
    format: str = Query(""),  # noqa: A002 - mirrors ldview's ?format= parameter
):
    if site_login_required(request) and not authenticated(request):
        return login_redirect()
    state = get_state(request)
    uri = uri.strip()
    if not uri:
        return render(request, "entity_lookup.html", {"profiles": state.registry.public_list()})

    target = state.registry.get(profile) if profile else None
    target = target or state.registry.for_uri(uri) or state.registry.default
    if target is None:
        return render(request, "error.html", {"message_key": "error.no_profile", "uri": uri}, 404)

    display = state.display_for(target)
    source = EntitySource(state.client, target, display)

    # Which tab the entity page opens on: ?view=table|graph overrides the profile's
    # default_entity_view setting. Anything else falls back to the configured default.
    entity_view = view.strip().lower() or display.default_entity_view
    if entity_view not in ("table", "graph"):
        entity_view = display.default_entity_view
    try:
        graph = await source.get_rdf_for_uri(uri)
    except ValueError as exc:
        return render(request, "error.html", {"message": str(exc), "uri": uri}, 400)
    except ResourceNotFound as exc:
        return render(
            request,
            "error.html",
            {"message_key": "error.not_found", "error": str(exc), "uri": uri},
            404,
        )

    rdf_format = negotiate(format, request.headers.get("accept"))
    if rdf_format:
        _bind_namespaces(graph, display.namespaces)
        content, content_type = serialize(graph, rdf_format)
        return Response(content, media_type=None, headers={"content-type": content_type})

    settings = state.settings
    lang = preferred_language(
        request.headers.get("accept-language"),
        settings.supported_languages,
        settings.default_language,
    )
    view = await build_entity_view(
        source,
        graph,
        uri,
        preferred_lang=lang,
        query_link=lambda q, _title: state.query_href(q, target),
    )
    view.update(
        {
            "profile": target.public_dict(target is state.registry.default),
            "entity_view": entity_view,
            "uri_href": lambda u: state.entity_href(u, target),
            "shorten_uri": lambda u: shorten_uri(u, display.namespaces),
            "skolem_pattern": display.skolem_uri_pattern,
            "current_lang": lang,
            "spo_href": lambda position, value: state.spo_href(position, value, target),
            "format_links": [
                (name, "/entity?" + urlencode({**request.query_params, "format": key}))
                for key, name in (("turtle", "Turtle"), ("json-ld", "JSON-LD"), ("xml", "RDF/XML"))
            ],
            "graph_url": "/entity/graph.json?" + urlencode({"uri": uri, "profile": target.key}),
        }
    )
    return render(request, "entity.html", view)


@router.get("/entity/graph.json", name="entity_graph")
async def entity_graph(
    request: Request,
    uri: str = Query(""),
    profile: str = Query(""),
    expand: bool = Query(False),
    predicate: str = Query(""),
    direction: str = Query(""),
    offset: int = Query(0, ge=0),
):
    """The entity graph view data: the neighbourhood of ``uri`` as Cytoscape.js elements.

    ``expand=1`` marks a node the user expanded (smaller cap per predicate). With
    ``predicate`` and ``direction`` (``out``/``in``) it returns the next neighbours of one
    "+N" group instead, after the first ``offset`` that the browser already shows.
    """
    if site_login_required(request) and not authenticated(request):
        return JSONResponse({"error": "login required"}, status_code=401)
    state = get_state(request)
    uri = uri.strip()
    if not uri:
        return JSONResponse({"error": "missing uri"}, status_code=400)
    target = state.registry.get(profile) if profile else None
    target = target or state.registry.for_uri(uri) or state.registry.default
    if target is None:
        return JSONResponse({"error": "no profile for this resource"}, status_code=404)
    display = state.display_for(target)
    if not display.show_graph_view:
        return JSONResponse({"error": "the graph view is disabled"}, status_code=404)

    lang = preferred_language(
        request.headers.get("accept-language"),
        state.settings.supported_languages,
        state.settings.default_language,
    )
    source = EntitySource(state.client, target, display)
    href = lambda u: state.entity_href(u, target)  # noqa: E731
    graph_href = lambda u: state.entity_graph_href(u, target) + "&expand=1"  # noqa: E731

    def page_href(parent: str, pred: str, page_direction: str) -> str:
        params = {"uri": parent, "profile": target.key, "predicate": pred}
        return "/entity/graph.json?" + urlencode({**params, "direction": page_direction})

    try:
        if predicate:
            data = await build_predicate_page(
                source, uri, predicate, direction, offset, href, graph_href, preferred_lang=lang
            )
        else:
            data = await build_neighbourhood(
                source,
                uri,
                href=href,
                graph_href=graph_href,
                preferred_lang=lang,
                page_href=page_href,
                expand=expand,
            )
    except SparqlError as exc:
        log.warning("Entity graph view query failed: %s", exc)
        return JSONResponse({"error": f"query failed: {exc}"}, status_code=502)
    except GraphStylesError as exc:
        log.error("Entity graph view: %s", exc)
        return JSONResponse({"error": str(exc)}, status_code=500)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ResourceNotFound as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    return JSONResponse(data)


# -- Graph browser (/spo) ---------------------------------------------------------------------
@router.get("/spo", name="spo")
async def spo_page(
    request: Request,
    s: str = Query(""),
    p: str = Query(""),
    o: str = Query(""),
    profile: str = Query(""),
    format: str = Query(""),  # noqa: A002 - mirrors ldview's ?format= parameter
) -> Response:
    """Browse the knowledge graph: one table of ``?s ?p ?o`` triples, filtered per position."""
    if site_login_required(request) and not authenticated(request):
        return login_redirect()
    state = get_state(request)
    target = state.registry.get(profile) if profile else None
    target = target or state.registry.default
    if target is None:
        return render(request, "error.html", {"message_key": "error.no_profile", "uri": ""}, 404)

    display = state.display_for(target)
    if display.browse_query:
        # The profile overrides the browse query with its own template.
        query = render_browse_query(display.browse_query, s, p, o)
    else:
        query = build_spo_query(s, p, o, display.label_predicates)
    log.debug(query)
    try:
        results = await state.client.select(target, query)
    except SparqlError as exc:
        return render(request, "error.html", {"message": str(exc), "uri": ""}, exc.status_code)

    rdf_format = negotiate(format, request.headers.get("accept"))
    if rdf_format:
        graph = _bind_namespaces(_results_graph(results), display.namespaces)
        content, content_type = serialize(graph, rdf_format)
        return Response(content, media_type=None, headers={"content-type": content_type})

    merged = dict(results) if results else {}
    merged["results"] = {"bindings": _merge_spo_rows(results)}
    return render(
        request,
        "spo.html",
        {
            # The browsed rows are merged onto the unique (s, p, o) triples, with the labels rolled up.
            "results": merged,
            "shorten": lambda uri: shorten_uri(uri, display.namespaces),
            "entity_href": lambda uri: state.entity_href(uri, target),
            "spo_href": lambda position, value: state.spo_href(position, value, target),
            "spo_links": True,
            "s": s,
            "p": p,
            "o": o,
            "profiles": state.registry.public_list(),
            "selected": target.public_dict(target is state.registry.default) if target else None,
            "format_links": [
                (name, "/spo?" + urlencode({**request.query_params, "format": key}))
                for key, name in (("turtle", "Turtle"), ("json-ld", "JSON-LD"), ("xml", "RDF/XML"))
            ],
            # Link that hands the browsed spo+label query to the query editor for finetuning.
            "share_query_href": state.query_href(query, target),
        },
    )


# -- Documentation (catch-all, registered last) ----------------------------------------------
async def docs_page(request: Request, path: str = ""):
    state = get_state(request)
    # Documentation is only served to logged-in visitors, except the pages with "access: public".
    if (
        site_login_required(request)
        and not authenticated(request)
        and not state.docs.is_public(path)
    ):
        return login_redirect()
    resolution = state.docs.resolve(path)
    if resolution.kind == "redirect":
        return RedirectResponse(resolution.location, status_code=301)
    if resolution.kind == "file" and resolution.path:
        return FileResponse(resolution.path)
    if resolution.kind in ("markdown", "notebook") and resolution.path:
        if resolution.kind == "markdown":
            text = resolution.path.read_text(encoding="utf-8")
            page = state.markdown.render(text, fallback_title=resolution.path.stem)
        else:
            page = state.notebook.render(resolution.path)
        current_url = state.docs.url_of(resolution.path)
        default_profile = state.registry.default
        return render(
            request,
            "doc.html",
            {
                "page": page,
                "nav": state.docs.nav(current_url),
                "current_url": current_url,
                # The docs footer shows the Markdown source file being rendered.
                "docs_source_path": state.docs.source_path_of(resolution.path),
                # The LODEON browser runtime (``runtime.js``) on ``shmarql`` blocks uses the
                # namespace hints of the default SPARQL profile for its CodeMirror editor.
                "namespaces": state.display_for(default_profile).namespaces
                if default_profile
                else {},
            },
        )
    if path in ("", "/"):
        # No documentation configured: show a small built-in home page.
        return render(request, "home.html", {"profiles": state.registry.public_list()})
    # The path did not resolve to a documentation page: before giving up with a 404, hand
    # content negotiation for entity IRIs (the path combined with the SITE_URI) to the entity
    # viewer.
    entity_response = await _entity_content_response(request, path)
    if entity_response is not None:
        return entity_response
    return render(
        request, "error.html", {"message": "404 - Page not found", "uri": "/" + path}, 404
    )
