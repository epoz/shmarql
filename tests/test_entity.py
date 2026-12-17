from urllib.parse import quote

import pytest
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import RDFS

from shmarql.config import Settings
from shmarql.entity.settings import DisplaySettings
from shmarql.entity.uri_utils import parse_wkt_geometry, shorten_uri
from shmarql.entity.view import group_predicates, process_subject
from shmarql.profiles import profile_key

from conftest import FIXTURES, MAIN_ENDPOINT, OTHER_ENDPOINT
from fake_endpoint import FakeSparqlEndpoint

REMBRANDT = "http://example.org/rembrandt"
MAIN_KEY = profile_key(MAIN_ENDPOINT)


def entity(client, uri=REMBRANDT, **kwargs):
    return client.get("/entity", params={"uri": uri, **kwargs.pop("params", {})}, **kwargs)


def test_lookup_form_without_uri(client):
    r = client.get("/entity")
    assert r.status_code == 200
    assert 'name="uri"' in r.text


def test_main_subject_table(client):
    r = entity(client)
    assert r.status_code == 200
    html = r.text
    assert "<h1>Rembrandt</h1>" in html
    assert 'class="description"' in html and "Dutch painter" in html
    assert 'class="properties-table"' in html
    # type badge, prefixed predicate names and linked object labels
    assert '<span class="prefix">schema:</span><span class="local">Person</span>' in html
    assert "birth<wbr>Date" in html
    assert "^^xsd:date" in html
    assert ">Saskia van Uylenburgh</a>" in html  # label fetched for a referenced URI
    href = f"/entity?uri={quote('http://example.org/saskia', safe='')}&amp;profile={MAIN_KEY}"
    assert href in html


def test_main_subject_has_spo_links_for_browse(client):
    """The main entity IRI at the top of the entity page offers the small SPO links."""
    html = entity(client).text
    assert 'class="spo-cell"' in html
    assert 'class="spo-link spo-s"' in html
    assert 'class="spo-link spo-p"' in html
    assert 'class="spo-link spo-o"' in html
    # clicking a SPO uses the entity IRI in a browse action (here: as subject)
    assert f'href="/spo?s={quote(REMBRANDT, safe="")}&amp;profile=' in html


def test_language_tabs_and_preferred_language(client):
    html = entity(client).text
    assert 'class="lang-tab active" data-lang="en"' in html
    nl = entity(client, headers={"Accept-Language": "nl-NL,nl;q=0.9"}).text
    assert "<h1>Rembrandt van Rijn</h1>" in nl
    assert "Nederlandse schilder" in nl.split('class="description"')[1][:200]
    assert 'class="lang-tab active" data-lang="nl"' in nl


def test_blank_nodes_are_rendered(client):
    html = entity(client).text
    assert 'class="blank-nodes-section"' in html
    # blank node objects link to an anchor on the page, labelled with the blank node label
    assert 'class="blank-node-ref">[Leiden]</a>' in html
    # skolemised IRIs are treated as blank nodes
    assert 'class="blank-node-ref">[Latin School]</a>' in html
    # predicate chain from the main subject to the nested blank node (geometry)
    section = html.split('class="blank-nodes-section"')[1]
    assert "hasGeometry" in section
    assert "birth" in section and "::" in section
    assert "POINT" in section


def test_blank_node_anchors_resolve(client):
    import re

    html = entity(client).text
    refs = set(re.findall(r'href="#(bn-[0-9a-f]+)" class="blank-node-ref"', html))
    ids = set(re.findall(r'class="blank-node" id="(bn-[0-9a-f]+)"', html))
    assert refs and refs <= ids


def test_html_literals_are_sanitized(client):
    html = entity(client).text
    assert '<span class="html-literal"><p>Some <b>bold</b> text</p></span>' in html
    assert "alert(1)" not in html.split('class="html-literal"')[1][:200]


def test_images(client):
    html = entity(client).text
    assert '<img src="http://images.example.org/rembrandt.jpg"' in html


def test_inverse_relations(client):
    html = entity(client).text
    assert 'class="inverse-relations-heading"' in html
    assert ">The Night Watch</a>" in html
    # Titus links via a blank node: [ .. ] -> parent :: person -> Rembrandt
    box = html.split(">Titus van Rijn</a>")[0].rsplit('class="blank-node inverse-relation-box"', 1)[
        1
    ]
    assert "parent" in box and "person" in box


def test_inverse_relations_query_link_when_truncated(settings, registry, data_graph):
    from fastapi.testclient import TestClient

    from shmarql.main import create_app

    for i in range(5):
        data_graph.add(
            (
                URIRef(f"http://example.org/work{i}"),
                URIRef("http://schema.org/creator"),
                URIRef(REMBRANDT),
            )
        )
    registry.display["max_inverse_subjects"] = 3
    app = create_app(settings, registry, transport=FakeSparqlEndpoint(data_graph).transport)
    with TestClient(app) as c:
        html = entity(c).text
    assert "show all 6 in the query editor" in html
    assert "/query?query=SELECT" in html and f"profile={MAIN_KEY}" in html


def test_inverse_relations_render_shortened_uris(settings, registry, data_graph):
    # an inverse subject without a label is rendered with its namespace prefix
    from fastapi.testclient import TestClient

    from shmarql.main import create_app

    data_graph.add(
        (URIRef("http://schema.org/actor"), URIRef("http://schema.org/knows"), URIRef(REMBRANDT))
    )
    app = create_app(settings, registry, transport=FakeSparqlEndpoint(data_graph).transport)
    with TestClient(app) as c:
        html = entity(c).text
    assert '<span class="prefix">schema:</span><span class="local">actor</span>' in html


def test_map_for_coordinates(client):
    html = entity(client, uri="http://example.org/leiden").text
    assert 'id="map"' in html
    assert '"latitude": 52.16' in html
    assert "/static/lodeon/vendor/leaflet/leaflet.js" in html


def test_content_negotiation(client):
    r = entity(client, params={"format": "turtle"})
    assert r.headers["content-type"].startswith("text/turtle")
    # the profile's namespaces are used for the prefixes of the serialization
    assert "@prefix schema:" in r.text
    g = Graph().parse(data=r.text, format="turtle")
    assert (URIRef(REMBRANDT), RDFS.label, Literal("Rembrandt", lang="en")) in g
    r = entity(client, headers={"Accept": "application/ld+json"})
    assert r.headers["content-type"].startswith("application/ld+json")
    r = entity(client, headers={"Accept": "text/html,application/xhtml+xml,*/*"})
    assert r.headers["content-type"].startswith("text/html")


def test_not_found_and_invalid(client):
    assert entity(client, uri="http://example.org/unknown").status_code == 404
    assert entity(client, uri="http://example.org/a>b").status_code == 400


def test_profile_selection(client, endpoint):
    entity(client)
    assert endpoint.requests[0]["url"].startswith(MAIN_ENDPOINT)
    endpoint.requests.clear()
    entity(client, uri="http://other.example/thing")  # matched by uri_prefixes
    assert endpoint.requests[0]["url"].startswith(OTHER_ENDPOINT)
    endpoint.requests.clear()
    entity(client, params={"profile": "other"})  # explicit profile wins
    assert endpoint.requests[0]["url"].startswith(OTHER_ENDPOINT)


def test_construct_fallbacks(settings, registry, data_graph):
    """When the complex CONSTRUCT fails, simpler queries are tried (like ldview)."""
    from fastapi.testclient import TestClient

    from shmarql.main import create_app

    endpoint = FakeSparqlEndpoint(data_graph, fail_on=("UNION", "OPTIONAL {\n        ?o ?p2"))
    app = create_app(settings, registry, transport=endpoint.transport)
    with TestClient(app) as c:
        r = entity(c)
    assert r.status_code == 200
    constructs = [q["query"] for q in endpoint.requests if "CONSTRUCT" in q["query"]]
    assert len(constructs) >= 3
    assert constructs[2].startswith("CONSTRUCT { <http://example.org/rembrandt> ?p ?o")


def test_construct_query_omits_dead_label_path_branch():
    """Without blank-node label paths the final UNION branch can never match ...

    ...and worse, it makes the query engine pick a pathological join plan: a CONSTRUCT that
    returns a handful of triples took ~40s. The branch is therefore dropped from the default
    construct query.
    """
    from shmarql.entity.source import _build_construct_query

    query = _build_construct_query(DisplaySettings(), "<http://example.org/rembrandt>")
    # The blank-node traversal branches are kept ...
    assert "UNION" in query
    assert "?o ?p2 ?o2" in query
    # ... but the (dead) blank-node label path branch is not.
    assert "?o ?pathPred ?target" not in query
    assert "VALUES ?pathPred" not in query
    assert query.lstrip().startswith("CONSTRUCT {")


def test_construct_query_keeps_label_path_branch_when_configured():
    from dataclasses import replace

    from shmarql.entity.source import _build_construct_query

    s = replace(DisplaySettings(), bn_label_predicate_paths=["http://example.org/labelPath"])
    query = _build_construct_query(s, "<http://example.org/rembrandt>")
    assert "UNION" in query
    assert "?pathPred ?target" in query
    assert "http://example.org/labelPath" in query


class FakeQueryCache:
    """Minimal stand-in for the Redis SPARQL query cache."""

    def __init__(self):
        self.store: dict[str, str] = {}
        self.keys: list[str] = []
        self.ttl = 300.0

    async def get(self, key: str) -> str | None:
        self.keys.append(key)
        return self.store.get(key)

    async def set(self, key: str, value: str, ttl: float | None = None) -> None:
        self.store[key] = value

    async def close(self) -> None:
        return None


def test_entity_queries_are_cached(settings, registry, data_graph):
    """With a query cache configured, repeat entity pages reuse the cached SPARQL results."""
    from fastapi.testclient import TestClient

    from shmarql.main import create_app

    endpoint = FakeSparqlEndpoint(data_graph)
    app = create_app(settings, registry, transport=endpoint.transport)
    cache = FakeQueryCache()
    app.state.shmarql.client.cache = cache  # type: ignore[attr-defined]
    with TestClient(app) as c:
        r1 = entity(c)
        assert r1.status_code == 200
        n_queries = len(endpoint.requests)

        r2 = entity(c)
        assert r2.status_code == 200
        # The second page reused the cached CONSTRUCT instead of querying again.
        assert len(endpoint.requests) == n_queries
        assert cache.keys


def test_per_profile_display_overrides(settings, registry, endpoint):
    from fastapi.testclient import TestClient

    from shmarql.main import create_app
    from shmarql.profiles import ProfileRegistry

    data = [
        {
            "name": "main",
            "endpoint": MAIN_ENDPOINT,
            "display": {
                "show_inverse_relations": False,
                "namespaces": {"sch": "http://schema.org/"},
            },
        }
    ]
    app = create_app(settings, ProfileRegistry.from_data(data), transport=endpoint.transport)
    with TestClient(app) as c:
        html = entity(c).text
    assert "inverse-relations-heading" not in html
    assert '<span class="prefix">sch:</span>' in html


def _tab_state(html):
    table_active = '<button type="button" class="entity-view-tab active" data-view="table"' in html
    graph_active = '<button type="button" class="entity-view-tab active" data-view="graph"' in html
    graph_visible = '<div id="entity-graph-view" class="entity-graph-view" data-graph-url=' in html
    table_hidden = '<div data-table-part hidden>' in html
    return table_active, graph_active, graph_visible, table_hidden


def test_entity_view_defaults_to_table(client):
    """Without config the /entity page opens on the table tab."""
    html = entity(client).text
    table_active, graph_active, graph_visible, table_hidden = _tab_state(html)
    assert table_active and not graph_active
    assert not graph_visible and not table_hidden


def test_entity_view_query_parameter_overrides(client):
    """?view=graph opens the graph tab, ?view=table the table tab."""
    graph_html = entity(client, params={"view": "graph"}).text
    table_active, graph_active, graph_visible, table_hidden = _tab_state(graph_html)
    assert graph_active and not table_active
    assert graph_visible and table_hidden

    table_html = entity(client, params={"view": "table"}).text
    table_active, graph_active, graph_visible, table_hidden = _tab_state(table_html)
    assert table_active and not graph_active
    assert not graph_visible and not table_hidden


def test_entity_view_unknown_parameter_falls_back_to_default(client):
    """An unsupported ?view= value falls back to the configured default (table)."""
    html = entity(client, params={"view": "bogus"}).text
    table_active, graph_active, _, _ = _tab_state(html)
    assert table_active and not graph_active


def test_default_entity_view_setting_opens_graph_tab(settings, registry, endpoint):
    """The profile's display.default_entity_view=graph opens the graph tab by default,
    overridable per request with ?view=table."""
    registry.display["default_entity_view"] = "graph"
    from fastapi.testclient import TestClient

    from shmarql.main import create_app

    app = create_app(settings, registry, transport=endpoint.transport)
    with TestClient(app) as c:
        html = entity(c).text
        table_html = entity(c, params={"view": "table"}).text
    table_active, graph_active, graph_visible, table_hidden = _tab_state(html)
    assert graph_active and not table_active
    assert graph_visible and table_hidden
    table_active, graph_active, graph_visible, table_hidden = _tab_state(table_html)
    assert table_active and not graph_active
    assert not graph_visible and not table_hidden


def test_default_entity_view_setting_must_be_valid(registry):
    """A display.default_entity_view other than table|graph is rejected."""
    registry.display["default_entity_view"] = "map"
    from shmarql.main import create_app

    with pytest.raises(ValueError, match="default_entity_view"):
        create_app(Settings(_env_file=None, site_title="x", docs_path=FIXTURES / "docs"), registry)


# -- unit tests ------------------------------------------------------------------------------
def test_process_subject_unit():
    s = DisplaySettings()
    g = Graph()
    subj, bn = URIRef("http://x/s"), BNode()
    g.add((subj, RDFS.label, Literal("S")))
    g.add((subj, URIRef("http://x/p"), bn))
    g.add((bn, RDFS.label, Literal("inner")))
    g.add((subj, URIRef("http://x/n"), Literal(3)))
    data = process_subject(subj, g, s, is_main_subject=True, id_uri="http://x/s")
    assert data["main_label"] == "S"
    rows = [r for grp in data["predicate_groups"] for r in grp["predicates"]]
    blank_row = next(r for r in rows if r["predicate"] == "http://x/p")
    assert blank_row["is_blank_object"] and blank_row["object_label"] == "inner"
    assert next(r for r in rows if r["predicate"] == "http://x/n")["is_numeric"]


def test_process_subject_foaf_thumbnail_is_an_image():
    s = DisplaySettings()
    g = Graph()
    subj = URIRef("http://x/s")
    g.add((subj, URIRef("http://xmlns.com/foaf/0.1/thumbnail"), URIRef("http://x/thumb.jpg")))
    data = process_subject(subj, g, s, is_main_subject=True, id_uri="http://x/s")
    assert [i["url"] for i in data["images"]] == ["http://x/thumb.jpg"]


def test_group_predicates_orders_configured_groups_first():
    rows = [{"predicate": "http://z"}, {"predicate": "http://a"}, {"predicate": "http://g1"}]
    groups = group_predicates(rows, [["http://g1"]])
    assert [r["predicate"] for r in groups[0]["predicates"]] == ["http://g1"]
    assert [r["predicate"] for r in groups[1]["predicates"]] == ["http://a", "http://z"]


def test_wkt_and_shorten():
    point = parse_wkt_geometry("POINT(4.49 52.16)")
    assert point["center"] == {"latitude": 52.16, "longitude": 4.49}
    poly = parse_wkt_geometry("POLYGON((0 0, 1 0, 1 1, 0 0))")
    assert poly["type"] == "polygon" and len(poly["coordinates"]) == 3
    assert parse_wkt_geometry("nonsense") is None
    ns = {"ex": "http://example.org/", "exd": "http://example.org/deep/"}
    assert shorten_uri("http://example.org/deep/x", ns) == {
        "prefix": "exd:",
        "local": "x",
        "uri": "http://example.org/deep/x",
    }
    assert shorten_uri("http://other/x", ns)["prefix"] == ""


def test_label_language_fallback(client):
    # Only "mul" and "ru" labels: "mul" wins over an arbitrary language.
    assert "<h1>Douglas Adams</h1>" in entity(client, uri="http://example.org/adams").text
    ru = entity(client, uri="http://example.org/adams", headers={"Accept-Language": "ru"})
    # "ru" is not a supported UI language, so the configured fallbacks still apply.
    assert "<h1>Douglas Adams</h1>" in ru.text


def test_pick_by_language_order():
    from shmarql.entity.labels import pick_by_language

    preds = ["http://p/pref", "http://p/label"]
    cands = [
        ("http://p/label", "de", "Hallo"),
        ("http://p/label", "mul", "Hi-mul"),
        ("http://p/pref", None, "Plain"),
        ("http://p/label", "nl", "Hoi"),
    ]
    assert pick_by_language(cands, preds, "nl", ["mul"]) == ("Hoi",)
    assert pick_by_language(cands, preds, "fr", ["mul"]) == ("Plain",)
    assert pick_by_language(cands[:2], preds, "fr", ["mul"]) == ("Hi-mul",)
    assert pick_by_language(cands[:1], preds, "fr", ["mul"]) == ("Hallo",)
    assert pick_by_language([], preds, "fr") is None
    # ISO 639-2 tags match their ISO 639-1 code, in either direction
    iso = [("http://p/label", "ger", "Deutsch"), ("http://p/label", "eng", "English")]
    assert pick_by_language(iso, preds, "de") == ("Deutsch",)
    assert pick_by_language(iso, preds, "en") == ("English",)
    assert pick_by_language(iso, preds, "deu") == ("Deutsch",)


def test_label_lookups_are_batched(settings, registry, endpoint):
    from fastapi.testclient import TestClient

    from shmarql.main import create_app

    registry.display["label_batch_size"] = 2
    app = create_app(settings, registry, transport=endpoint.transport)
    with TestClient(app) as c:
        html = entity(c, uri="http://example.org/adams").text
    label_queries = [q for q in endpoint.requests if q["query"].startswith("SELECT ?s ?p ?l")]
    filtered = [q for q in label_queries if "FILTER(LCASE(LANG" in q["query"]]
    assert len(filtered) == 2  # four referenced URIs, two per batch
    # Leiden has only a Dutch label: one unfiltered query for it alone
    assert len(label_queries) == 3
    assert ">Saskia van Uylenburgh</a>" in html and ">Titus van Rijn</a>" in html
    assert ">Leiden</a>" in html


def test_labels_of_urn_iris_and_iso639_2_tags(settings, registry):
    from fastapi.testclient import TestClient
    from rdflib import Graph

    from shmarql.main import create_app

    g = Graph().parse(
        data="""
        @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
        <http://example.org/item> <http://example.org/place> <urn:edm:Place:1> ,
                                                             <urn:edm:Place:2> .
        <urn:edm:Place:1> skos:prefLabel "Dresden"@ger .
        <urn:edm:Place:2> skos:prefLabel "Weimar"@deu , "Weimar (en)"@eng .
        """,
        format="turtle",
    )
    # German data: "de" as fallback language; the UI language is en or nl
    registry.display["fallback_languages"] = ["de"]
    app = create_app(settings, registry, transport=FakeSparqlEndpoint(g).transport)
    with TestClient(app) as c:
        en = entity(c, uri="http://example.org/item", headers={"Accept-Language": "en"}).text
        nl = entity(c, uri="http://example.org/item", headers={"Accept-Language": "nl"}).text
    # urn: IRIs are looked up; "eng" counts as "en", "deu" as "de"
    assert ">Weimar (en)</a>" in en
    assert ">Weimar</a>" in nl  # no Dutch label: the "de" fallback picks "deu"
    # "ger" matches the "de" fallback in the query's language filter
    assert ">Dresden</a>" in en and ">Dresden</a>" in nl


def test_range_label_from_begin_and_end():
    from shmarql.entity.labels import range_label

    assert range_label(["1790"], ["1832"]) == "1790–1832"
    assert range_label(["2018"], ["2018"]) == "2018"
    assert range_label(["1790"], []) == "1790"
    assert range_label([], ["1832"]) == "1832"
    assert range_label([" "], []) is None
    # several values: earliest begin, latest end
    assert range_label(["1795", "1790"], ["1830", "1832"]) == "1790–1832"


def test_time_spans_are_labelled_begin_to_end(settings, registry):
    from fastapi.testclient import TestClient
    from rdflib import Graph

    from shmarql.main import create_app

    g = Graph().parse(
        data="""
        @prefix edm: <http://www.europeana.eu/schemas/edm/> .
        <http://example.org/event> a edm:Event ;
            edm:occuredAt <urn:edm:TimeSpan:1> , <urn:edm:TimeSpan:2> .
        <urn:edm:TimeSpan:1> a edm:TimeSpan ; edm:begin "1790" ; edm:end "1832" .
        <urn:edm:TimeSpan:2> a edm:TimeSpan ; edm:begin "2018" ; edm:end "2018" .
        """,
        format="turtle",
    )
    app = create_app(settings, registry, transport=FakeSparqlEndpoint(g).transport)
    with TestClient(app) as c:
        table = entity(c, uri="http://example.org/event").text
        heading = entity(c, uri="urn:edm:TimeSpan:1").text
        graph = c.get("/entity/graph.json", params={"uri": "http://example.org/event"}).json()
    assert ">1790–1832</a>" in table and ">2018</a>" in table
    assert "<h1>1790–1832</h1>" in heading
    labels = {n["data"]["id"]: n["data"]["label"] for n in graph["elements"]["nodes"]}
    assert labels["urn:edm:TimeSpan:1"] == "1790–1832"
    assert labels["urn:edm:TimeSpan:2"] == "2018"
    # the event itself has no label property and keeps its IRI
    assert labels["http://example.org/event"] == "http://example.org/event"


def test_edm_and_ore_iris_are_shortened_by_default():
    ns = DisplaySettings().namespaces

    assert shorten_uri("http://www.europeana.eu/schemas/edm/currentLocation", ns) == {
        "prefix": "edm:",
        "local": "currentLocation",
        "uri": "http://www.europeana.eu/schemas/edm/currentLocation",
    }
    assert shorten_uri("http://www.openarchives.org/ore/terms/Aggregation", ns)["prefix"] == "ore:"
