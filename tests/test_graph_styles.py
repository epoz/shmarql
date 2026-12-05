"""Node colours of the entity graph view: the styles file, its matching rules and wiring."""

import pytest
from fastapi.testclient import TestClient

from shmarql.entity.graph_styles import (
    BUILTIN_STYLES,
    GraphStylesError,
    load_graph_styles,
    parse_graph_styles,
)
from shmarql.main import create_app
from shmarql.profiles import ProfileError, ProfileRegistry

from conftest import MAIN_ENDPOINT

EX = "http://example.org/"
PERSON = "http://schema.org/Person"
PAINTING = "http://schema.org/Painting"
EDM = "http://www.europeana.eu/schemas/edm/"

STYLES = {
    "classes": {
        PERSON: {"color": "#AC5D11", "label": "Person"},
        PAINTING: {"color": "#9d1f3d", "label": "Painting"},
    },
    "instances": {EX + "saskia": {"color": "#54a24b", "label": "Saskia"}},
    "prefixes": {
        EX: {"color": "#50807d", "label": "Example"},
        EX + "night": {"color": "#b374aa", "label": "Night"},
    },
    "other": {"color": "#6262a5", "label": "Other"},
}


# -- matching ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "uri, types, expected",
    [
        (EX + "saskia", [PERSON], "instance:" + EX + "saskia"),  # instance beats all
        (EX + "nightwatch", [PAINTING], "prefix:" + EX + "night"),  # longest prefix
        (EX + "rembrandt", [PERSON], "prefix:" + EX),  # prefix beats class
        ("http://other.org/x", [PAINTING, PERSON], "class:" + PERSON),  # file order
        ("http://other.org/x", ["http://other.org/Thing"], "other"),
        ("http://other.org/x", [], "other"),
    ],
)
def test_style_for_follows_instance_prefix_class_other_order(uri, types, expected):
    styles = parse_graph_styles(STYLES)

    assert styles.style_for(uri, types).key == expected


def test_colours_are_normalised_to_lower_case():
    styles = parse_graph_styles(STYLES)

    assert styles.style_for("http://other.org/x", [PERSON]).color == "#ac5d11"


def test_legend_lists_instances_prefixes_classes_then_other():
    legend = parse_graph_styles(STYLES).legend()

    assert [e["match"] for e in legend] == [
        "instance", "prefix", "prefix", "class", "class", "other",
    ]  # fmt: skip
    assert legend[3] == {
        "key": "class:" + PERSON,
        "color": "#ac5d11",
        "label": "Person",
        "match": "class",
        "iri": PERSON,
        "shape": "ellipse",
        "hollow": False,
    }


def test_shape_and_hollow_are_read():
    styles = parse_graph_styles(
        {
            "classes": {PERSON: {"color": "#6262a5", "shape": "diamond"}},
            "other": {"color": "#6262a5", "hollow": True},
        }
    )

    assert styles.classes[0][1].shape == "diamond"
    assert styles.other.hollow is True and styles.other.shape == "ellipse"


def test_label_defaults_to_the_iri_and_other_to_the_builtin_default():
    styles = parse_graph_styles({"classes": {PERSON: {"color": "#111111"}}})

    assert styles.classes[0][1].label == PERSON
    assert styles.other.color == "#6262a5"


# -- validation ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "data, message",
    [
        (["not", "a", "mapping"], "must be a mapping"),
        ({"colours": {}}, "unknown sections"),
        ({"classes": [PERSON]}, "mapping of IRIs"),
        ({"classes": {PERSON: "#ac5d11"}}, "expected a mapping"),
        ({"classes": {PERSON: {"color": "orange"}}}, "#rrggbb"),
        ({"classes": {PERSON: {"color": "#ac5d11", "size": 3}}}, "unknown keys"),
        ({"classes": {PERSON: {"color": "#ac5d11", "shape": "star"}}}, "'shape' must be one of"),
        ({"classes": {PERSON: {"color": "#ac5d11", "hollow": "yes"}}}, "true or false"),
        ({"classes": {PERSON: {"color": "#ac5d11", "label": " "}}}, "non-empty"),
        ({"other": {"color": "#12345"}}, "#rrggbb"),
    ],
)
def test_malformed_styles_are_rejected_with_the_reason(data, message):
    with pytest.raises(GraphStylesError, match=message):
        parse_graph_styles(data, "test.yaml")


def test_empty_file_gives_only_the_other_style(tmp_path):
    path = tmp_path / "empty.yaml"
    path.write_text("", encoding="utf-8")

    styles = load_graph_styles(str(path))

    assert [e["key"] for e in styles.legend()] == ["other"]


def test_missing_file_names_the_file(tmp_path):
    with pytest.raises(GraphStylesError, match="missing.yaml"):
        load_graph_styles(str(tmp_path / "missing.yaml"))


def test_invalid_yaml_is_reported(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("classes: {unclosed", encoding="utf-8")

    with pytest.raises(GraphStylesError, match="not valid YAML"):
        load_graph_styles(str(path))


def test_changed_file_is_read_again(tmp_path):
    path = tmp_path / "styles.yaml"
    path.write_text("other: {color: '#111111'}\n", encoding="utf-8")
    assert load_graph_styles(str(path)).other.color == "#111111"

    path.write_text("other: {color: '#222222'}\n", encoding="utf-8")
    import os

    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    assert load_graph_styles(str(path)).other.color == "#222222"


def test_builtin_edm_styles_cover_the_four_classes_and_the_cho():
    styles = load_graph_styles()

    keys = {e["key"] for e in styles.legend()}
    for cls in ("ProvidedCHO", "Agent", "Event", "Place"):
        assert "class:" + EDM + cls in keys
    assert "class:http://www.w3.org/2004/02/skos/core#Concept" in keys
    assert styles.style_for("urn:x", [EDM + "ProvidedCHO"]).color == "#9d1f3d"
    assert styles.style_for("urn:x", [EDM + "TimeSpan"]).color == "#1199ee"
    # the indigo classes share a colour and differ by shape; untyped is a hollow circle
    indigo = {
        EDM + "WebResource": "round-rectangle",
        "http://www.openarchives.org/ore/terms/Aggregation": "hexagon",
        EDM + "PhysicalThing": "diamond",
    }
    for cls, shape in indigo.items():
        style = styles.style_for("urn:x", [cls])
        assert (style.color, style.shape, style.hollow) == ("#6262a5", shape, False)
    untyped = styles.style_for("urn:x", [])
    assert (untyped.key, untyped.color, untyped.hollow) == ("other", "#6262a5", True)
    assert BUILTIN_STYLES.is_file()


# -- profiles: path resolution ---------------------------------------------------------------
def test_relative_styles_path_is_resolved_against_the_profiles_file(tmp_path):
    (tmp_path / "profiles.yaml").write_text(
        "display: {graph_styles: global.yaml}\n"
        "profiles:\n"
        f"  - name: main\n    endpoint: {MAIN_ENDPOINT}\n"
        "    display: {graph_styles: styles/main.yaml}\n",
        encoding="utf-8",
    )

    registry = ProfileRegistry.from_yaml(tmp_path / "profiles.yaml")

    assert registry.display["graph_styles"] == str(tmp_path / "global.yaml")
    assert registry.default.display["graph_styles"] == str(tmp_path / "styles" / "main.yaml")


def test_styles_path_must_be_a_string():
    with pytest.raises(ProfileError, match="graph_styles"):
        ProfileRegistry.from_data(
            {"profiles": [{"name": "m", "endpoint": MAIN_ENDPOINT, "display": {"graph_styles": 3}}]}
        )


# -- the endpoint ------------------------------------------------------------------------------
def app_client(settings, endpoint, display):
    registry = ProfileRegistry.from_data(
        {
            "profiles": [
                {
                    "name": "main",
                    "title": "Main store",
                    "endpoint": MAIN_ENDPOINT,
                    "uri_prefixes": [EX],
                    "display": display,
                }
            ]
        }
    )
    return TestClient(
        create_app(settings=settings, registry=registry, transport=endpoint.transport)
    )


def test_graph_json_colours_nodes_and_sends_the_legend(settings, endpoint, tmp_path):
    styles = tmp_path / "styles.yaml"
    styles.write_text(
        f"classes:\n  {PERSON}: {{color: '#ac5d11', label: Person}}\n"
        f"instances:\n  {EX}nightwatch: {{color: '#b374aa', label: The painting}}\n",
        encoding="utf-8",
    )
    with app_client(settings, endpoint, {"graph_styles": str(styles)}) as client:
        data = client.get("/entity/graph.json", params={"uri": EX + "rembrandt"}).json()

    nodes = {n["data"]["id"]: n["data"] for n in data["elements"]["nodes"]}
    assert nodes[EX + "saskia"]["color"] == "#ac5d11"  # a schema:Person neighbour
    assert nodes[EX + "nightwatch"]["style"] == "instance:" + EX + "nightwatch"
    assert nodes[EX + "adams"]["style"] == "other"  # no class
    assert nodes[EX + "saskia"]["shape"] == "ellipse" and nodes[EX + "saskia"]["hollow"] is False
    assert "color" not in next(n for n in nodes.values() if n["kind"] == "literal")
    assert [e["label"] for e in data["legend"]] == ["The painting", "Person", "Other resource"]


def test_broken_styles_file_is_a_server_error_naming_the_file(settings, endpoint, tmp_path):
    styles = tmp_path / "broken.yaml"
    styles.write_text("classes: {x: {color: red}}\n", encoding="utf-8")
    with app_client(settings, endpoint, {"graph_styles": str(styles)}) as client:
        r = client.get("/entity/graph.json", params={"uri": EX + "rembrandt"})

    assert r.status_code == 500
    assert "broken.yaml" in r.json()["error"]


def test_entity_page_has_a_legend_container(client):
    html = client.get("/entity", params={"uri": EX + "rembrandt"}).text

    assert 'class="entity-graph-legend"' in html
    assert "Current entity" in html
