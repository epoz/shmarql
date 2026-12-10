"""The entity graph view: one entity's neighbourhood as Cytoscape.js elements.

The outgoing side comes from the entity's own CONSTRUCT query (including its blank-node
subtrees), the incoming side from the inverse-relations query, so the graph shows the same
data as the entity page tables.

Blank (and skolemised) nodes have no identity outside the entity description, so they
are never expanded on their own. They are returned as grey nodes on ``expanded`` edges;
every path through them is also returned as one ``collapsed`` edge
(``entity —p1 › p2→ target``), so the browser can switch views without a new request.
Edges that touch no blank node are drawn in both views.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import nh3
from rdflib import RDF, BNode, Graph, Literal, URIRef
from rdflib.term import Node

from .graph_styles import GraphStyles, load_graph_styles
from .inverse import HOP1, HOP2
from .labels import best_label
from .settings import DisplaySettings
from .source import EntitySource
from .uri_utils import shorten_uri
from .view import is_blank_like

BOTH, EXPANDED, COLLAPSED = "both", "expanded", "collapsed"
# "+N" nodes take their owner's colour (grey under a blank node); the browser draws the
# page's own entity blue, so it also gives that entity's "+N" nodes the blue.
BLANK_OWNER_COLOR = "#9aa0a6"
SYNTHETIC = {HOP1, HOP2}


def _digest(*parts: str) -> str:
    return hashlib.sha1("\x00".join(parts).encode("utf-8")).hexdigest()[:16]


def _short(uri: str, settings: DisplaySettings) -> str:
    short = shorten_uri(uri, settings.namespaces)
    return f"{short['prefix']}{short['local']}" if short["prefix"] else uri


class _Elements:
    """Nodes and edges by id, with a cap on the number of (non-summary) nodes."""

    def __init__(self, max_nodes: int):
        self.nodes: dict[str, dict] = {}
        self.edges: dict[str, dict] = {}
        self.max_nodes = max_nodes
        self.limit_reached = False

    def add_node(self, node_id: str, data: dict, force: bool = False) -> bool:
        """Add a node unless the cap is reached; ``True`` when the node is in the graph."""
        if node_id in self.nodes:
            return True
        if not force and len(self.nodes) >= self.max_nodes:
            self.limit_reached = True
            return False
        self.nodes[node_id] = {"id": node_id, **data}
        return True

    def add_edge(
        self, source: str, target: str, predicates: list[str], view: str, settings, **extra
    ) -> None:
        edge_id = "e-" + _digest(source, target, view, *predicates)
        self.edges.setdefault(
            edge_id,
            {
                "id": edge_id,
                "source": source,
                "target": target,
                "predicates": predicates,
                "label": " › ".join(_short(p, settings) for p in predicates),
                "view": view,
                **extra,
            },
        )


def _types(graph: Graph | None, node: Node, settings: DisplaySettings) -> list[dict]:
    if graph is None:
        return []
    uris = sorted({str(t) for t in graph.objects(node, RDF.type)})
    priority = settings.type_predicate_priority
    uris.sort(key=lambda t: priority.index(t) if t in priority else len(priority))
    return [{"uri": t, "short": _short(t, settings)} for t in uris]


def _literal_data(lit: Literal, predicate: str, settings: DisplaySettings) -> dict:
    value = str(lit)
    if lit.datatype == RDF.HTML or predicate in settings.html_literal_predicates:
        # Node labels are plain text: drop the markup instead of showing it.
        value = html.unescape(nh3.clean(value, tags=set()))
    value = " ".join(value.split())
    limit = max(1, settings.graph_literal_max_length)
    label = value if len(value) <= limit else value[: limit - 1].rstrip() + "…"
    if lit.language:
        label += f" @{lit.language}"
    return {
        "kind": "literal",
        "label": label,
        "value": value,
        "language": lit.language,
        "datatype": _short(str(lit.datatype), settings) if lit.datatype else None,
    }


def more_node_id(parent_id: str, direction: str, key: tuple) -> str:
    """The id of the "+N" node of one group (parent, direction, predicate path)."""
    return "more-" + _digest(parent_id, direction, *key)


def build_elements(
    id_uri: str,
    graph: Graph,
    settings: DisplaySettings,
    href: Callable[[str], str],
    graph_href: Callable[[str], str],
    inverse_graph: Graph | None = None,
    inverse_counts: dict[str, int] | None = None,
    preferred_lang: str | None = None,
    page_href: Callable[[str, str, str], str] | None = None,
    cap: int | None = None,
) -> dict[str, Any]:
    """Cytoscape elements for the neighbourhood of ``id_uri``.

    ``cap`` overrides ``graph_max_edges_per_predicate`` (an expanded node uses the smaller
    ``graph_expand_edges_per_predicate``). ``page_href(uri, predicate, direction)`` gives the
    link that loads further neighbours of a "+N" node; only direct (no blank-node) groups
    of a resource can be paged.

    URI nodes whose label is not in the graphs get ``label: None`` and are completed by
    :func:`complete_labels`.
    """
    centre = URIRef(id_uri)
    include = set(settings.graph_include_predicates)
    exclude = set(settings.graph_exclude_predicates) | {str(RDF.type)}
    cap = max(0, settings.graph_max_edges_per_predicate if cap is None else cap)
    elements = _Elements(max(1, settings.graph_max_nodes))

    def label_in(g: Graph | None, node: Node) -> str | None:
        if g is None:
            return None
        return best_label(
            g,
            node,
            settings.label_predicates,
            preferred_lang,
            settings.fallback_languages,
            date_range=settings.date_range_predicates,
        )

    def uri_node(uri: str, g: Graph | None, is_centre: bool = False) -> dict:
        return {
            "kind": "uri",
            "uri": uri,
            "label": label_in(g, URIRef(uri)),
            "types": _types(g, URIRef(uri), settings),
            "href": href(uri),
            "graph_href": graph_href(uri),
            "centre": is_centre,
        }

    def more_node(parent_id: str, key: tuple, count: int, predicates: list[str], direction):
        node_id = more_node_id(parent_id, direction, key)
        data = {
            "kind": "more",
            "label": f"+{count}",
            "count": count,
            "predicates": predicates,
            "direction": direction,
            # not "parent": Cytoscape.js reads that as a compound node's parent
            "owner": parent_id,
            "href": href(id_uri),
        }
        parent_is_resource = elements.nodes.get(parent_id, {}).get("kind") == "uri"
        if page_href is not None and parent_is_resource and len(predicates) == 1:
            data["page_href"] = page_href(parent_id, predicates[0], direction)
        elements.add_node(node_id, data, force=True)
        return node_id

    elements.add_node(id_uri, uri_node(id_uri, graph, is_centre=True))

    # -- outgoing: the entity and its blank-node subtrees, breadth first -------------------
    blank_children: dict[str, list[tuple[str, str]]] = {}
    queue: list[tuple[Node, str]] = [(centre, id_uri)]
    seen_blank: set[str] = set()
    while queue:
        subject, subject_id = queue.pop(0)
        subject_is_blank = subject != centre
        by_predicate: dict[str, list[Node]] = {}
        for _s, p, o in graph.triples((subject, None, None)):
            pred = str(p)
            if pred in exclude or (not subject_is_blank and include and pred not in include):
                continue
            by_predicate.setdefault(pred, []).append(o)
        for pred in sorted(by_predicate):
            objects = sorted(
                set(by_predicate[pred]), key=lambda o: (isinstance(o, Literal), str(o))
            )
            dropped = max(0, len(objects) - cap)
            for obj in objects[:cap]:
                if isinstance(obj, Literal):
                    obj_id = "lit-" + _digest(subject_id, pred, obj.n3())
                    data = _literal_data(obj, pred, settings)
                    data["origin"] = id_uri  # whose neighbourhood brought it
                    obj_is_blank = False
                elif is_blank_like(obj, settings):
                    obj_id = "bn-" + _digest(str(obj))
                    data = {
                        "kind": "blank",
                        "label": label_in(graph, obj) or "",
                        "node": None if isinstance(obj, BNode) else str(obj),
                        "types": _types(graph, obj, settings),
                    }
                    obj_is_blank = True
                else:
                    obj_id = str(obj)
                    data = uri_node(obj_id, graph)
                    obj_is_blank = False
                if not elements.add_node(obj_id, data):
                    dropped += 1
                    continue
                if subject_is_blank:
                    blank_children.setdefault(subject_id, []).append((obj_id, pred))
                view = EXPANDED if (obj_is_blank or subject_is_blank) else BOTH
                elements.add_edge(subject_id, obj_id, [pred], view, settings, direction="out")
                if obj_is_blank and obj_id not in seen_blank:
                    seen_blank.add(obj_id)
                    queue.append((obj, obj_id))
            if dropped:
                more_id = more_node(subject_id, (pred,), dropped, [pred], "out")
                if subject_is_blank:
                    blank_children.setdefault(subject_id, []).append((more_id, pred))
                view = EXPANDED if subject_is_blank else BOTH
                elements.add_edge(subject_id, more_id, [pred], view, settings, direction="out")

    # -- collapsed edges: every path from a resource through blank nodes ----------------
    def collapse(origin: str, blank_id: str, path: list[str], visited: set[str]) -> None:
        children = blank_children.get(blank_id, [])
        if not children:
            # A blank node without (shown) properties stays visible in the collapsed view.
            elements.nodes[blank_id]["leaf"] = True
            elements.add_edge(origin, blank_id, path, COLLAPSED, settings, direction="out")
            return
        for child_id, pred in children:
            child_kind = elements.nodes[child_id]["kind"]
            if child_kind == "blank" and child_id not in visited:
                collapse(origin, child_id, [*path, pred], visited | {child_id})
            else:
                elements.add_edge(
                    origin, child_id, [*path, pred], COLLAPSED, settings, direction="out"
                )

    for edge in list(elements.edges.values()):
        source_kind = elements.nodes[edge["source"]]["kind"]
        target_kind = elements.nodes[edge["target"]]["kind"]
        if source_kind != "blank" and target_kind == "blank":
            collapse(edge["source"], edge["target"], list(edge["predicates"]), {edge["target"]})

    # -- incoming: resources pointing at the entity, directly or through blank nodes -----
    if inverse_graph is not None:
        groups: dict[tuple[str, ...], set[str]] = {}
        for s, p, _o in inverse_graph.triples((None, None, centre)):
            if p in SYNTHETIC or not isinstance(s, URIRef) or s == centre:
                continue
            if is_blank_like(s, settings):
                continue
            hops = [str(h) for hop in (HOP1, HOP2) for h in inverse_graph.objects(s, hop)][:2]
            path = (*hops, str(p))
            if any(pred in exclude for pred in path) or (include and str(p) not in include):
                continue
            groups.setdefault(path, set()).add(str(s))
        for path in sorted(groups):
            subjects = sorted(groups[path])
            total = len(subjects)
            if len(path) == 1 and inverse_counts:
                total = max(total, inverse_counts.get(path[0], total))
            shown = 0
            for subject_uri in subjects[:cap]:
                if not elements.add_node(subject_uri, uri_node(subject_uri, inverse_graph)):
                    continue
                elements.add_edge(
                    subject_uri,
                    id_uri,
                    list(path),
                    BOTH,
                    settings,
                    direction="in",
                    via_blank=len(path) > 1,
                )
                shown += 1
            if total > shown:
                more_id = more_node(id_uri, path, total - shown, list(path), "in")
                elements.add_edge(
                    more_id, id_uri, list(path), BOTH, settings, direction="in",
                    via_blank=len(path) > 1,
                )  # fmt: skip

    return {
        "centre": id_uri,
        "node_limit_reached": elements.limit_reached,
        "elements": {
            "nodes": [{"data": n} for n in elements.nodes.values()],
            "edges": [{"data": e} for e in elements.edges.values()],
        },
    }


def complete_labels(
    result: dict[str, Any],
    labels: dict[str, str],
    types: dict[str, list[str]],
    settings: DisplaySettings,
    styles: GraphStyles | None = None,
) -> dict[str, Any]:
    """Fill in looked-up labels and types, and the node colours; add the legend."""
    for node in result["elements"]["nodes"]:
        data = node["data"]
        if data["kind"] != "uri":
            continue
        if not data["label"]:
            data["label"] = labels.get(data["uri"]) or _short(data["uri"], settings)
        if not data["types"] and data["uri"] in types:
            data["types"] = [{"uri": t, "short": _short(t, settings)} for t in types[data["uri"]]]
        if styles is not None:
            style = styles.style_for(data["uri"], [t["uri"] for t in data["types"]])
            data["color"] = style.color
            data["style"] = style.key
            data["shape"] = style.shape
            data["hollow"] = style.hollow
    if styles is not None:
        result["legend"] = styles.legend()
    colours = {n["data"]["id"]: n["data"].get("color") for n in result["elements"]["nodes"]}
    for node in result["elements"]["nodes"]:
        data = node["data"]
        if data["kind"] == "more":
            data["color"] = colours.get(data["owner"]) or BLANK_OWNER_COLOR
    return result


async def build_neighbourhood(
    source: EntitySource,
    id_uri: str,
    href: Callable[[str], str],
    graph_href: Callable[[str], str],
    preferred_lang: str | None = None,
    page_href: Callable[[str, str, str], str] | None = None,
    expand: bool = False,
) -> dict[str, Any]:
    """Query the profile and return the graph view elements for ``id_uri``.

    ``expand`` marks a node the user expanded: it gets ``graph_expand_edges_per_predicate``
    neighbours per predicate instead of ``graph_max_edges_per_predicate``.

    Raises ``ValueError`` for an invalid IRI and ``ResourceNotFound`` when the entity has
    no triples, like the entity page, and ``GraphStylesError`` for a broken styles file.
    """
    settings = source.settings
    styles = load_graph_styles(settings.graph_styles)  # before any query: fail fast
    graph = await source.get_rdf_for_uri(id_uri)
    inverse_graph = inverse_counts = None
    if settings.graph_include_inverse:
        inverse_graph, inverse_counts = await asyncio.gather(
            source.get_inverse_relations_graph(id_uri),
            source.get_inverse_relations_counts(id_uri),
        )
    result = build_elements(
        id_uri,
        graph,
        settings,
        href=href,
        graph_href=graph_href,
        inverse_graph=inverse_graph,
        inverse_counts=inverse_counts,
        preferred_lang=preferred_lang,
        page_href=page_href,
        cap=settings.graph_expand_edges_per_predicate if expand else None,
    )
    return await _finish(source, result, styles, preferred_lang)


async def _finish(source: EntitySource, result: dict, styles, preferred_lang) -> dict[str, Any]:
    """Look up the missing labels and types, then colour the nodes."""
    uri_nodes = [n["data"] for n in result["elements"]["nodes"] if n["data"]["kind"] == "uri"]
    labels, types = await asyncio.gather(
        source.get_labels_for_uris([d["uri"] for d in uri_nodes if not d["label"]], preferred_lang),
        source.get_types_for_uris([d["uri"] for d in uri_nodes if not d["types"]]),
    )
    result = complete_labels(result, labels, types, source.settings, styles)
    # Images for the details panel, for resources of graph_thumbnail_classes (after the
    # type lookup above, which fills in the classes of neighbours).
    wanted = set(source.settings.graph_thumbnail_classes)
    with_image = [d for d in uri_nodes if wanted & {t["uri"] for t in d["types"]}]
    if with_image:
        thumbnails = await source.get_thumbnails_for_uris([d["uri"] for d in with_image])
        for data in with_image:
            if data["uri"] in thumbnails:
                data["thumbnail"] = thumbnails[data["uri"]]
    return result


async def build_predicate_page(
    source: EntitySource,
    id_uri: str,
    predicate: str,
    direction: str,
    offset: int,
    href: Callable[[str], str],
    graph_href: Callable[[str], str],
    preferred_lang: str | None = None,
) -> dict[str, Any]:
    """The next neighbours of one "+N" group: ``predicate`` from (out) or to (in) ``id_uri``.

    Returns the first ``offset`` + page size neighbours in a stable order; the browser adds
    the first page size of them it does not show yet (so a different order on the server
    never skips a neighbour), and ``total`` lets it update the "+N" count.
    """
    if direction not in ("out", "in"):
        raise ValueError(f"direction must be 'out' or 'in', got {direction!r}")
    settings = source.settings
    styles = load_graph_styles(settings.graph_styles)
    page = max(1, settings.graph_expand_edges_per_predicate)
    offset = max(0, offset)
    page_graph, total = await asyncio.gather(
        source.get_predicate_page(id_uri, predicate, direction, offset + page),
        source.count_predicate(id_uri, predicate, direction),
    )
    page_settings = replace(settings, graph_include_predicates=[predicate])
    result = build_elements(
        id_uri,
        page_graph if direction == "out" else Graph(),
        page_settings,
        href=href,
        graph_href=graph_href,
        inverse_graph=page_graph if direction == "in" else None,
        preferred_lang=preferred_lang,
        cap=offset + page,
    )
    result.update(
        {
            "page": {
                "more_id": more_node_id(id_uri, direction, (predicate,)),
                "owner": id_uri,
                "predicate": predicate,
                "direction": direction,
                "page_size": page,
                "total": total,
            }
        }
    )
    return await _finish(source, result, styles, preferred_lang)
