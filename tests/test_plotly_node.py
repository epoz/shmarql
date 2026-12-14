"""Tests for the shmarql-* comment directives that request a plotly chart.

Only ``barchart`` and ``piechart`` views are supported (no map settings).
``shmarql-label`` is rendered as a title above the results. The directive
comment lines are kept in the query.
"""

from shmarql.plotly_node import (
    build_plotly_figure,
    build_plotly_node_spec,
    parse_query_directives,
)


def test_parse_query_directives():
    q = """# shmarql-view: barchart
# shmarql-x: type
# shmarql-y: count
SELECT ?type ?count WHERE { ?s a ?type }"""
    assert parse_query_directives(q) == {
        "view": ["barchart"],
        "x": ["type"],
        "y": ["count"],
    }


def test_parse_query_directives_ignores_other_comments():
    q = """# a plain comment
# shmarql-view: piechart
# shmarql-names: type
# shmarql-values: count
SELECT ?type ?count WHERE { ?s a ?type }"""
    assert parse_query_directives(q) == {
        "view": ["piechart"],
        "names": ["type"],
        "values": ["count"],
    }


def test_build_plotly_node_spec_barchart():
    q = """# shmarql-view: barchart
# shmarql-x: type
# shmarql-y: count
SELECT ?type ?count WHERE { ?s a ?type }"""
    spec = build_plotly_node_spec(q)
    assert spec is not None
    assert spec["version"] == 2
    assert spec["renderer"] == "plotly"
    assert spec["sourceMode"] == "sparql"
    assert spec["chartType"] == "bar"
    assert spec["mapping"] == {"x": "type", "y": "count"}
    # the query is unchanged: the directive comments are kept
    assert spec["source"] == q


def test_build_plotly_node_spec_piechart_defaults():
    q = """# shmarql-view: piechart
SELECT ?type ?count WHERE { ?s a ?type }"""
    spec = build_plotly_node_spec(q)
    assert spec is not None
    assert spec["chartType"] == "pie"
    assert spec["mapping"] == {"label": "label", "value": "value"}


def test_build_plotly_node_spec_none_without_chart_view():
    assert build_plotly_node_spec("SELECT * WHERE { ?s ?p ?o }") is None
    # resource view and unknown views are not chart views
    assert build_plotly_node_spec("# shmarql-view: resource\nSELECT * WHERE { ?s ?p ?o }") is None


def test_build_plotly_figure_bar_uses_inferred_columns():
    # A query with only `# shmarql-view: barchart` gets its mapping inferred
    # from the result columns (first categorical for x, first numeric for y).
    results = {
        "head": {"vars": ["type", "count"]},
        "results": {
            "bindings": [
                {"type": {"type": "uri", "value": "http://schema.org/Person"},
                 "count": {"type": "literal", "value": "3"}},
                {"type": {"type": "uri", "value": "http://schema.org/Place"},
                 "count": {"type": "literal", "value": "2"}},
            ]
        },
    }
    spec = build_plotly_node_spec(
        "# shmarql-view: barchart\nSELECT ?type ?count WHERE { ?s a ?type }"
    )
    assert spec is not None
    figure = build_plotly_figure(spec, results)
    assert figure["data"] == [
        {"type": "bar", "x": ["http://schema.org/Person", "http://schema.org/Place"], "y": [3.0, 2.0]}
    ]


def test_build_plotly_figure_bar_with_explicit_mapping():
    results = {
        "head": {"vars": ["type", "count"]},
        "results": {
            "bindings": [
                {"type": {"type": "uri", "value": "http://schema.org/Person"},
                 "count": {"type": "literal", "value": "3"}},
                {"type": {"type": "uri", "value": "http://schema.org/Place"},
                 "count": {"type": "literal", "value": "2"}},
            ]
        },
    }
    spec = build_plotly_node_spec(
        "# shmarql-view: barchart\n# shmarql-x: type\n# shmarql-y: count\nSELECT ?type ?count WHERE { ?s a ?type }"
    )
    assert spec is not None
    figure = build_plotly_figure(spec, results)
    assert figure["data"] == [
        {"type": "bar", "x": ["http://schema.org/Person", "http://schema.org/Place"], "y": [3.0, 2.0]}
    ]


def test_build_plotly_figure_pie():
    results = {
        "head": {"vars": ["type", "count"]},
        "results": {
            "bindings": [
                {"type": {"type": "uri", "value": "http://schema.org/Person"},
                 "count": {"type": "literal", "value": "3"}},
                {"type": {"type": "uri", "value": "http://schema.org/Place"},
                 "count": {"type": "literal", "value": "2"}},
            ]
        },
    }
    spec = build_plotly_node_spec(
        "# shmarql-view: piechart\n# shmarql-names: type\n# shmarql-values: count\nSELECT ?type ?count WHERE { ?s a ?type }"
    )
    assert spec is not None
    figure = build_plotly_figure(spec, results)
    assert figure["data"] == [
        {"type": "pie", "labels": ["http://schema.org/Person", "http://schema.org/Place"], "values": [3.0, 2.0]}
    ]


def test_build_plotly_figure_pie_infers_columns():
    results = {
        "head": {"vars": ["type", "count"]},
        "results": {
            "bindings": [
                {"type": {"type": "uri", "value": "http://schema.org/Person"},
                 "count": {"type": "literal", "value": "3"}},
                {"type": {"type": "uri", "value": "http://schema.org/Place"},
                 "count": {"type": "literal", "value": "2"}},
            ]
        },
    }
    spec = build_plotly_node_spec(
        "# shmarql-view: piechart\nSELECT ?type ?count WHERE { ?s a ?type }"
    )
    assert spec is not None
    figure = build_plotly_figure(spec, results)
    assert figure["data"] == [
        {"type": "pie", "labels": ["http://schema.org/Person", "http://schema.org/Place"], "values": [3.0, 2.0]}
    ]


def test_build_plotly_figure_skips_unbound_rows():
    results = {
        "head": {"vars": ["type", "count"]},
        "results": {
            "bindings": [
                {"type": {"type": "uri", "value": "http://schema.org/Person"}},
            ]
        },
    }
    spec = build_plotly_node_spec(
        "# shmarql-view: barchart\n# shmarql-x: type\n# shmarql-y: count\nSELECT ?type ?count WHERE { ?s a ?type }"
    )
    assert spec is not None
    figure = build_plotly_figure(spec, results)
    assert figure["data"] == [{"type": "bar", "x": [], "y": []}]


def test_fragments_endpoint_renders_label_above_table(client):
    q = """# shmarql-label: My Label
SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 5"""
    r = client.post("/shmarql/fragments/sparql", data={"query": q})
    assert r.status_code == 200
    assert '<div class="shmarql-label">My Label</div>' in r.text
    # the table is still rendered below the label
    assert '<table class="sparql-results">' in r.text


def test_fragments_endpoint_renders_label_above_plotly_figure(client):
    q = """# shmarql-view: barchart
# shmarql-label: Where Goethe's Faust is held
SELECT ?type (xsd:integer(COUNT(?s)) AS ?count) WHERE { ?s a ?type } GROUP BY ?type
"""
    r = client.post("/shmarql/fragments/sparql", data={"query": q})
    assert r.status_code == 200
    assert '<div class="shmarql-label">Where Goethe&#39;s Faust is held</div>' in r.text
    assert '<figure class="lodeon-visualization">' in r.text
    assert "Plotly.newPlot" in r.text
