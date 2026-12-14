"""Build LODEON plotly node specs from SPARQL queries with ``shmarql-*`` comment directives.

The ``# shmarql-*`` comment lines are legal SPARQL comments: they are *not* removed
from the query, which is passed on to the triplestore unchanged.
"""

from __future__ import annotations


def parse_query_directives(query: str) -> dict[str, list[str]]:
    """Extract ``shmarql-<key>: <value>`` comments from a SPARQL query.

    Returns a dict mapping the setting key (``view``, ``x``, ``y``, ``names``,
    ``values``, ...) to the list of values given for it.
    """
    settings: dict[str, list[str]] = {}
    for line in query.splitlines():
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        comment = stripped.lstrip("#").strip()
        if not comment.startswith("shmarql-"):
            continue
        # ``shmarql-<key>: <value>`` -> setting key ``<key>``, value ``<value>``.
        rest = comment[len("shmarql-") :]
        if ":" not in rest:
            continue
        key, _, value = rest.partition(":")
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        settings.setdefault(key, []).append(value)
    return settings


def chart_view(settings: dict[str, list[str]]) -> str | None:
    """The chart view requested via ``shmarql-view``, if any.

    Returns ``"barchart"`` or ``"piechart"``; ``None`` when the query does not
    request a chart view.
    """
    views = settings.get("view") or [""]
    view = views[0]
    if view.endswith("chart"):
        return view
    return None


def build_plotly_node_spec(query: str) -> dict | None:
    """Build a LODEON plotly node spec from the query's ``shmarql-*`` directives.

    Supports ``# shmarql-view: barchart`` and ``# shmarql-view: piechart``
    (with ``shmarql-x``/``shmarql-y`` or ``shmarql-names``/``shmarql-values``).
    Other directives (``shmarql-label``, the map settings) are not supported yet.

    Returns ``None`` when the query does not request a chart view.
    """
    settings = parse_query_directives(query)
    view = chart_view(settings)
    if view is None:
        return None
    if view == "barchart":
        mapping = {
            "x": (settings.get("x") or ["label"])[0],
            "y": (settings.get("y") or ["value"])[0],
        }
        chart_type = "bar"
    elif view == "piechart":
        mapping = {
            "label": (settings.get("names") or ["label"])[0],
            "value": (settings.get("values") or ["value"])[0],
        }
        chart_type = "pie"
    else:
        return None
    return {
        "version": 2,
        "renderer": "plotly",
        "sourceMode": "sparql",
        "source": query,
        "chartType": chart_type,
        "mapping": mapping,
    }


def _row_value(row: dict, var: str):
    """The value of ``var`` in ``row``, or ``None`` if unbound."""
    cell = row.get(var)
    return cell.get("value") if cell else None


def _is_numeric_column(values: list) -> bool:
    """True if all non-``None`` values can be cast to float."""
    for value in values:
        if value is None:
            continue
        try:
            float(value)
        except (TypeError, ValueError):
            return False
    return True


def _categorical_and_numeric(columns: dict[str, list]) -> tuple[list[str], list[str]]:
    """Split variable names into (categorical, numeric)."""
    categorical: list[str] = []
    numeric: list[str] = []
    for var, values in columns.items():
        if _is_numeric_column(values):
            numeric.append(var)
        else:
            categorical.append(var)
    return categorical, numeric


def _resolve_mapping(chart_type: str, mapping: dict, columns: dict[str, list]) -> dict:
    """Complete ``mapping`` using the result's columns.

    Explicit mappings win; otherwise the first categorical/numeric column is
    used (so a query with only ``# shmarql-view: barchart`` still gets a bar
    chart over the natural columns).
    """
    categorical, numeric = _categorical_and_numeric(columns)
    if chart_type == "bar":
        x = mapping.get("x")
        if x not in categorical:
            x = categorical[0] if categorical else None
        y = mapping.get("y")
        if y not in numeric:
            y = numeric[0] if numeric else None
        return {"x": x, "y": y}
    if chart_type == "pie":
        label = mapping.get("label")
        if label not in categorical:
            label = categorical[0] if categorical else None
        value = mapping.get("value")
        if value not in numeric:
            value = numeric[0] if numeric else None
        return {"label": label, "value": value}
    raise ValueError(f"Unsupported chart type: {chart_type}")


def build_plotly_figure(spec: dict, results: dict) -> dict:
    """Build a plotly figure (``{data, layout, config}``) from query results.

    Supports the bar (``barchart``) and pie (``piechart``) chart types defined
    by :func:`build_plotly_node_spec`. Rows where a mapped column is unbound
    are skipped; numeric values must be castable to float.
    """
    mapping = dict(spec.get("mapping") or {})
    chart_type = spec.get("chartType")
    bindings = ((results.get("results") or {}).get("bindings")) or []

    # Collect the variables of the results.
    columns: dict[str, list] = {}
    for row in bindings:
        for var in row:
            columns.setdefault(var, [])
    for row in bindings:
        for var in columns:
            columns[var].append(_row_value(row, var))

    mapping = _resolve_mapping(chart_type, mapping, columns)

    if chart_type == "bar":
        x_var = mapping.get("x")
        y_var = mapping.get("y")
        xs: list = []
        ys: list[float] = []
        for row in bindings:
            x = _row_value(row, x_var) if x_var else None
            y = _row_value(row, y_var) if y_var else None
            if x is None or y is None:
                continue
            try:
                ys.append(float(y))
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Column {y_var} has a non-numeric value: {y!r}"
                ) from exc
            xs.append(x)
        data = [{"type": "bar", "x": xs, "y": ys}]
    elif chart_type == "pie":
        label_var = mapping.get("label")
        value_var = mapping.get("value")
        labels: list = []
        values: list[float] = []
        for row in bindings:
            label = _row_value(row, label_var) if label_var else None
            value = _row_value(row, value_var) if value_var else None
            if label is None or value is None:
                continue
            try:
                values.append(float(value))
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Column {value_var} has a non-numeric value: {value!r}"
                ) from exc
            labels.append(label)
        data = [{"type": "pie", "labels": labels, "values": values}]
    else:
        raise ValueError(f"Unsupported chart type: {chart_type}")

    return {"data": data, "layout": {}, "config": {}}
