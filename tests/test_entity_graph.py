"""The entity graph view: /entity/graph.json, the elements builder and the Graph tab."""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from rdflib import Graph

from shmarql.entity.neighbourhood import build_elements
from shmarql.entity.settings import DisplaySettings
from shmarql.main import create_app
from shmarql.profiles import ProfileRegistry

from conftest import MAIN_ENDPOINT

EX = "http://example.org/"
SCHEMA = "http://schema.org/"
REMBRANDT = EX + "rembrandt"


def graph_json(client, uri=REMBRANDT, **params):
    return client.get("/entity/graph.json", params={"uri": uri, **params})


def nodes(data, kind=None):
    found = [n["data"] for n in data["elements"]["nodes"]]
    return [n for n in found if kind is None or n["kind"] == kind]


def edges(data, view=None):
    found = [e["data"] for e in data["elements"]["edges"]]
    return [e for e in found if view is None or e["view"] == view]


def node(data, node_id):
    return next(n for n in nodes(data) if n["id"] == node_id)


def build(turtle: str, centre=EX + "a", inverse: str | None = None, **settings):
    g = Graph().parse(data="@prefix ex: <http://example.org/> .\n" + turtle, format="turtle")
    inverse_graph = None
    if inverse is not None:
        inverse_graph = Graph().parse(
            data="@prefix ex: <http://example.org/> .\n" + inverse, format="turtle"
        )
    return build_elements(
        centre,
        g,
        replace(DisplaySettings(), **settings),
        href=lambda u: "/entity?uri=" + u,
        graph_href=lambda u: "/entity/graph.json?uri=" + u,
        inverse_graph=inverse_graph,
    )


# -- the endpoint ------------------------------------------------------------------------------
def test_centre_and_labelled_neighbours(client):
    r = graph_json(client)
    assert r.status_code == 200
    data = r.json()
    assert data["centre"] == REMBRANDT
    centre = node(data, REMBRANDT)
    assert centre["centre"] is True and centre["label"] == "Rembrandt"
    assert [t["short"] for t in centre["types"]] == ["schema:Person"]
    saskia = node(data, EX + "saskia")
    # label and type of an outgoing neighbour come from the endpoint lookups
    assert saskia["label"] == "Saskia van Uylenburgh"
    assert [t["short"] for t in saskia["types"]] == ["schema:Person"]
    assert saskia["graph_href"].startswith("/entity/graph.json?uri=http")
    assert saskia["href"].startswith("/entity?uri=http")


def test_literals_are_nodes_showing_their_value(client):
    data = graph_json(client).json()
    literals = {n["label"]: n for n in nodes(data, "literal")}
    assert literals["1606-07-15"]["datatype"] == "xsd:date"
    assert "Rembrandt van Rijn @nl" in literals
    # HTML literals become plain text; script content is dropped
    assert "Some bold text" in literals
    assert not any("alert" in label or "<" in label for label in literals)


def test_blank_nodes_have_expanded_and_collapsed_edges(client):
    data = graph_json(client).json()
    blank_labels = {n["label"] for n in nodes(data, "blank")}
    assert {"Leiden", "Latin School"} <= blank_labels
    # skolemised IRIs are blank nodes, but keep their IRI for the info panel
    school = next(n for n in nodes(data, "blank") if n["label"] == "Latin School")
    assert school["node"].endswith("/.well-known/genid/school1")
    to_blank = [e for e in edges(data, "expanded") if e["source"] == REMBRANDT]
    assert {e["label"] for e in to_blank} == {"schema:alumniOf", "schema:birthPlace"}
    paths = {tuple(e["predicates"]) for e in edges(data, "collapsed")}
    assert (
        SCHEMA + "birthPlace",
        "http://www.opengis.net/ont/geosparql#hasGeometry",
        "http://www.opengis.net/ont/geosparql#asWKT",
    ) in paths
    assert all(e["source"] == REMBRANDT for e in edges(data, "collapsed"))


def test_inverse_relations_also_through_blank_nodes(client):
    data = graph_json(client).json()
    incoming = {e["source"]: e for e in edges(data) if e["direction"] == "in"}
    assert incoming[EX + "nightwatch"]["label"] == "schema:creator"
    assert incoming[EX + "nightwatch"]["via_blank"] is False
    titus = incoming[EX + "titus"]
    assert titus["predicates"] == [SCHEMA + "parent", SCHEMA + "person"]
    assert titus["via_blank"] is True and titus["view"] == "both"
    assert node(data, EX + "nightwatch")["label"] == "The Night Watch"


def test_rdf_type_and_image_predicates_are_not_edges(client):
    data = graph_json(client).json()
    predicates = {p for e in edges(data) for p in e["predicates"]}
    assert "http://www.w3.org/1999/02/22-rdf-syntax-ns#type" not in predicates
    assert SCHEMA + "image" not in predicates


def test_missing_unknown_and_invalid_uris(client):
    assert client.get("/entity/graph.json").status_code == 400
    r = graph_json(client, uri=EX + "nothing-here")
    assert r.status_code == 404 and "error" in r.json()
    assert graph_json(client, uri=EX + "a> } DROP ALL {").status_code == 400


@pytest.fixture
def no_graph_client(settings, endpoint):
    registry = ProfileRegistry.from_data(
        {
            "profiles": [
                {
                    "name": "main",
                    "title": "Main store",
                    "endpoint": MAIN_ENDPOINT,
                    "uri_prefixes": [EX],
                    "display": {"show_graph_view": False},
                }
            ]
        }
    )
    app = create_app(settings=settings, registry=registry, transport=endpoint.transport)
    with TestClient(app) as c:
        yield c


def test_graph_view_can_be_disabled_per_profile(no_graph_client):
    assert graph_json(no_graph_client).status_code == 404
    html = no_graph_client.get("/entity", params={"uri": REMBRANDT}).text
    assert "entity-graph-view" not in html and "entity-graph.js" not in html


# -- the Graph tab -----------------------------------------------------------------------------
def test_entity_page_has_graph_tab(client):
    html = client.get("/entity", params={"uri": REMBRANDT}).text
    assert 'data-view="graph"' in html and 'data-view="table"' in html
    assert 'data-graph-url="/entity/graph.json?uri=http%3A%2F%2Fexample.org%2Frembrandt' in html
    assert '<script src="/static/js/entity-graph.js"></script>' in html
    # Cytoscape is loaded by entity-graph.js on first use, not with the page
    assert "cytoscape.min.js" not in html
    # the table parts that the Graph tab hides
    assert html.count("data-table-part") >= 3
    # the browser-side cap on nodes across expansions, and its message
    assert 'data-max-total-nodes="1000"' in html
    assert "maximum of 1000 nodes" in html
    assert 'id="graph-reset"' in html


def test_total_node_cap_follows_the_profile_setting(settings, endpoint):
    registry = ProfileRegistry.from_data(
        {
            "profiles": [
                {
                    "name": "main",
                    "title": "Main store",
                    "endpoint": MAIN_ENDPOINT,
                    "uri_prefixes": [EX],
                    "display": {"graph_max_total_nodes": 300},
                }
            ]
        }
    )
    app = create_app(settings=settings, registry=registry, transport=endpoint.transport)
    with TestClient(app) as c:
        html = c.get("/entity", params={"uri": REMBRANDT}).text
    assert 'data-max-total-nodes="300"' in html and "maximum of 300 nodes" in html


def test_vendored_cytoscape_is_served(client):
    r = client.get("/static/vendor/cytoscape/cytoscape.min.js")
    assert r.status_code == 200 and "Cytoscape Consortium" in r.text[:200]


# -- the elements builder ----------------------------------------------------------------------
def test_include_predicates_filter_the_first_hop_only():
    data = build(
        """ex:a ex:knows ex:b ; ex:likes ex:c ; ex:born [ ex:place ex:p ; ex:year "1900" ] .""",
        inverse="ex:d ex:knows ex:a . ex:e ex:hates ex:a .",
        graph_include_predicates=[EX + "knows", EX + "born"],
    )
    ids = {n["id"] for n in nodes(data)}
    assert EX + "b" in ids and EX + "c" not in ids
    # inside the included blank-node subtree all predicates are kept
    assert EX + "p" in ids
    assert EX + "d" in ids and EX + "e" not in ids


def test_per_predicate_cap_summarises_the_rest():
    objects = ", ".join(f"ex:n{i}" for i in range(5))
    data = build(f"ex:a ex:knows {objects} .", graph_max_edges_per_predicate=2)
    assert len(nodes(data, "uri")) == 3  # the centre and two neighbours
    (more,) = nodes(data, "more")
    assert more["count"] == 3 and more["label"] == "+3"
    assert any(e["target"] == more["id"] for e in edges(data, "both"))


def test_node_limit_counts_dropped_neighbours():
    objects = ", ".join(f"ex:n{i}" for i in range(5))
    data = build(f"ex:a ex:knows {objects} .", graph_max_nodes=3)
    assert data["node_limit_reached"] is True
    assert len(nodes(data, "uri")) == 3
    assert nodes(data, "more")[0]["count"] == 3


def test_inverse_counts_beyond_the_fetched_subjects():
    g = Graph().parse(data="<http://example.org/a> <http://example.org/p> 'x' .", format="turtle")
    inverse = Graph().parse(
        data="<http://example.org/s1> <http://example.org/made> <http://example.org/a> .",
        format="turtle",
    )
    data = build_elements(
        EX + "a",
        g,
        DisplaySettings(),
        href=str,
        graph_href=str,
        inverse_graph=inverse,
        inverse_counts={EX + "made": 40},
    )
    (more,) = nodes(data, "more")
    assert more["count"] == 39 and more["direction"] == "in"


def test_blank_node_without_properties_stays_in_collapsed_view():
    data = build("ex:a ex:has [] .")
    (blank,) = nodes(data, "blank")
    assert blank.get("leaf") is True
    assert [e["target"] for e in edges(data, "collapsed")] == [blank["id"]]


def test_unlabelled_uris_are_completed_later():
    data = build("ex:a ex:knows ex:b .")
    assert node(data, EX + "b")["label"] is None
