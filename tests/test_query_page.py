import json
import re

from shmarql.profiles import profile_key

from conftest import MAIN_ENDPOINT, OTHER_ENDPOINT


def _profiles_json(html: str) -> list[dict]:
    match = re.search(
        r'<script id="profiles-data" type="application/json">(.*?)</script>', html, re.S
    )
    assert match
    return json.loads(match.group(1))


def _namespaces_json(html: str) -> dict:
    match = re.search(
        r'<script id="shmarql-namespaces" type="application/json">(.*?)</script>', html, re.S
    )
    assert match
    return json.loads(match.group(1))


def test_query_page_has_codemirror_and_profile_autocomplete(client):
    r = client.get("/query")
    assert r.status_code == 200
    assert "/static/codemirror/codemirror.js" in r.text
    assert "/static/codemirror/sparql.js" in r.text
    # PREFIX namespace auto-suggest uses the vendored show-hint module
    assert "/static/codemirror/show-hint.js" in r.text
    assert "/static/codemirror/show-hint.css" in r.text
    assert "/static/js/sparql-editor.js" in r.text
    assert '<textarea id="query-editor"' in r.text
    assert 'id="profile-input"' in r.text and 'role="combobox"' in r.text
    # the default profile is pre-selected
    assert f'id="profile-key" name="profile" value="{profile_key(MAIN_ENDPOINT)}"' in r.text
    profiles = _profiles_json(r.text)
    assert {p["name"] for p in profiles} == {"main", "other"}
    assert all("endpoint" not in p for p in profiles)


def test_query_page_preselects_profile_and_query(client):
    r = client.get("/query", params={"profile": "other", "query": "ASK { ?s ?p ?o }"})
    assert f'value="{profile_key(OTHER_ENDPOINT)}"' in r.text
    assert 'value="Other store"' in r.text
    assert "ASK { ?s ?p ?o }" in r.text


def test_query_page_escapes_query(client):
    r = client.get("/query", params={"query": "</textarea><script>alert(1)</script>"})
    assert "<script>alert(1)</script>" not in r.text


def test_query_page_hides_the_profile_picker_with_a_single_profile(settings, endpoint):
    # with a single profile there is nothing to select: the picker is not shown
    from fastapi.testclient import TestClient

    from shmarql.main import create_app
    from shmarql.profiles import ProfileRegistry

    single = ProfileRegistry.from_data(
        {
            "default": "main",
            "profiles": [
                {
                    "name": "main",
                    "title": "Main store",
                    "description": "The test triplestore",
                    "endpoint": MAIN_ENDPOINT,
                    "headers": {"X-Api-Key": "secret"},
                    "uri_prefixes": ["http://example.org/"],
                }
            ],
        }
    )
    app = create_app(settings, single, transport=endpoint.transport)
    with TestClient(app) as c:
        r = c.get("/query")
        assert r.status_code == 200
        assert 'for="profile-input"' not in r.text
        assert 'id="profile-endpoint"' not in r.text
        # the profile input stays in the DOM for the runtime, but is hidden
        assert 'id="profile-input"' in r.text
        assert 'class="profile-input" hidden' in r.text
        # the default profile is still submitted with the query
        assert f'id="profile-key" name="profile" value="{profile_key(MAIN_ENDPOINT)}"' in r.text


def test_query_page_renders_the_namespaces_for_shortened_iris(client):
    # the result table shows prefixed IRIs (e.g. schema:knows) via the namespaces of the profile
    r = client.get("/query")
    assert r.status_code == 200
    namespaces = _namespaces_json(r.text)
    assert namespaces.get("schema") == "http://schema.org/"
    assert namespaces.get("rdf") == "http://www.w3.org/1999/02/22-rdf-syntax-ns#"


def test_static_assets_are_served(client):
    for path in (
        "/static/js/profile-picker.js",
        "/static/js/sparql-editor.js",
        "/static/js/spo.js",
        "/static/js/query.js",
        "/static/codemirror/codemirror.js",
        "/static/codemirror/show-hint.js",
        "/static/codemirror/show-hint.css",
        "/static/css/shmarql.css",
        "/static/css/entity.css",
        "/static/lodeon/scripts/runtime.js",
    ):
        assert client.get(path).status_code == 200, path


# -- Query downloads ---------------------------------------------------------------------------
def test_query_download_as_csv(client, endpoint):
    # a SELECT query downloads as comma-separated values with a header row of variable names
    r = client.get(
        "/query", params={"query": "SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 2", "format": "csv"}
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert 'attachment; filename="sparql-results.csv"' in r.headers["content-disposition"]
    lines = r.text.splitlines()
    assert lines[0] == "s,p,o"
    assert len(lines) == 3  # the header row and the two solution rows


def test_query_download_as_tsv(client, endpoint):
    # a TSV download is tab-separated like the CSV download, with the same header row
    r = client.get(
        "/query", params={"query": "SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 2", "format": "tsv"}
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/tab-separated-values")
    assert r.text.splitlines()[0] == "s\tp\to"


def test_query_download_as_json(client, endpoint):
    # the JSON download is the raw SPARQL JSON results
    r = client.get(
        "/query", params={"query": "SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 2", "format": "json"}
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/sparql-results+json")
    assert r.json()["head"]["vars"] == ["s", "p", "o"]
    assert len(r.json()["results"]["bindings"]) == 2


def test_query_download_as_json_of_an_ask_query(client):
    # an ask only offers the JSON download: the raw results carry the boolean answer
    r = client.get("/query", params={"query": "ASK { ?s ?p ?o }", "format": "json"})
    assert r.status_code == 200
    assert r.json()["boolean"] is True


def test_query_download_as_turtle_of_a_construct_query(client, endpoint):
    # a CONSTRUCT query downloads as RDF, like the /spo graph browser
    r = client.get(
        "/query",
        params={"query": "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o } LIMIT 3", "format": "turtle"},
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/turtle")
    assert 'attachment; filename="sparql-results.ttl"' in r.headers["content-disposition"]
    assert "@prefix" in r.text or "<" in r.text


def test_query_download_as_json_ld_of_a_construct_query(client, endpoint):
    r = client.get(
        "/query",
        params={"query": "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o } LIMIT 3", "format": "json-ld"},
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/ld+json")


def test_query_download_as_rdf_xml_of_a_construct_query(client, endpoint):
    r = client.get(
        "/query",
        params={"query": "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o } LIMIT 3", "format": "xml"},
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/rdf+xml")


def test_query_download_as_rdf_of_a_select_query_renders_the_page(client):
    # RDF downloads are offered for CONSTRUCT queries only; a SELECT result falls back to the page
    r = client.get(
        "/query", params={"query": "SELECT * WHERE { ?s ?p ?o } LIMIT 1", "format": "turtle"}
    )
    assert r.status_code == 200
    assert '<textarea id="query-editor"' in r.text


def test_query_download_as_unknown_format_renders_the_page(client):
    r = client.get(
        "/query", params={"query": "SELECT * WHERE { ?s ?p ?o } LIMIT 1", "format": "doesnotexist"}
    )
    assert r.status_code == 200
    assert '<textarea id="query-editor"' in r.text


def test_query_download_formats_depending_on_the_query(client):
    # CONSTRUCT queries offer the RDF downloads of the /spo graph browser; SELECT/ASK the results
    from shmarql.routes.pages import _download_formats, _query_kind

    assert _query_kind("CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }") == "construct"
    assert _query_kind("DESCRIBE <http://example.org/rembrandt> WHERE { ?s ?p ?o }") == "construct"
    assert _query_kind("SELECT * WHERE { ?s ?p ?o }") == "select"
    assert _query_kind("ASK { ?s ?p ?o }") == "ask"
    assert {key for key, _name in _download_formats("construct")} == {"turtle", "json-ld", "xml"}
    assert {key for key, _name in _download_formats("select")} == {"csv", "tsv", "json"}
    assert {key for key, _name in _download_formats("ask")} == {"json"}
