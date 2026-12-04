"""Node colours and legend labels for the entity graph view, read from a YAML file.

A styles file has four optional sections; each entry maps an IRI (or IRI prefix) to a colour
(``#rrggbb``) and an optional legend label::

    classes:                  # rdf:type classes; the order is the priority
      http://www.europeana.eu/schemas/edm/ProvidedCHO: {color: "#9d1f3d", label: Object}
    instances:                # single resources; win over everything else
      http://d-nb.info/gnd/118540238: {color: "#…", label: Goethe}
    prefixes:                 # resources whose IRI starts with the prefix; the longest wins
      http://d-nb.info/gnd/: {color: "#…", label: GND}
    other: {color: "#6262a5", label: Other resource}

A resource gets the style of its IRI (``instances``), else of the longest matching prefix,
else of its first class in ``classes`` order, else ``other``. Without a configured file the
built-in DDB-EDM styles (``graph-styles.edm.yaml`` next to this module) are used.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

BUILTIN_STYLES = Path(__file__).with_name("graph-styles.edm.yaml")
SECTIONS = ("classes", "instances", "prefixes", "other")
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_OTHER = {"color": "#6262a5", "label": "Other resource"}


class GraphStylesError(ValueError):
    """The styles file is missing or malformed."""


@dataclass(frozen=True)
class Style:
    key: str
    color: str
    label: str
    match: str  # "instance", "prefix", "class" or "other"
    iri: str = ""

    def legend_entry(self) -> dict[str, str]:
        return {
            "key": self.key,
            "color": self.color,
            "label": self.label,
            "match": self.match,
            "iri": self.iri,
        }


@dataclass(frozen=True)
class GraphStyles:
    instances: dict[str, Style]
    prefixes: tuple[tuple[str, Style], ...]  # in file order
    classes: tuple[tuple[str, Style], ...]  # in file order = priority
    other: Style

    def style_for(self, uri: str, types: list[str]) -> Style:
        """The style of a resource with IRI ``uri`` and classes ``types``."""
        if uri in self.instances:
            return self.instances[uri]
        matching = [(p, s) for p, s in self.prefixes if uri.startswith(p)]
        if matching:
            return max(matching, key=lambda item: len(item[0]))[1]
        for class_iri, style in self.classes:
            if class_iri in types:
                return style
        return self.other

    def legend(self) -> list[dict[str, str]]:
        """All styles in legend order: instances, prefixes, classes, other."""
        styles = [*self.instances.values()]
        styles += [s for _p, s in self.prefixes]
        styles += [s for _c, s in self.classes]
        styles.append(self.other)
        return [s.legend_entry() for s in styles]


def _entry(value: Any, where: str, iri: str) -> tuple[str, str]:
    if not isinstance(value, dict):
        raise GraphStylesError(f"{where}: expected a mapping with 'color' (and 'label')")
    unknown = set(value) - {"color", "label"}
    if unknown:
        raise GraphStylesError(f"{where}: unknown keys {sorted(unknown)}")
    color = value.get("color")
    if not isinstance(color, str) or not COLOR.match(color):
        raise GraphStylesError(f"{where}: 'color' must be a #rrggbb hex colour, got {color!r}")
    label = value.get("label", iri)
    if not isinstance(label, str) or not label.strip():
        raise GraphStylesError(f"{where}: 'label' must be a non-empty string")
    return color.lower(), label.strip()


def _section(data: dict, name: str, match: str, source: str) -> list[tuple[str, Style]]:
    section = data.get(name) or {}
    if not isinstance(section, dict):
        raise GraphStylesError(f"{source}: '{name}' must be a mapping of IRIs to styles")
    result = []
    for iri, value in section.items():
        iri = str(iri)
        color, label = _entry(value, f"{source}: {name} › {iri}", iri)
        result.append((iri, Style(f"{match}:{iri}", color, label, match, iri)))
    return result


def parse_graph_styles(data: Any, source: str = "graph styles") -> GraphStyles:
    """Validate the parsed YAML ``data`` and build the styles."""
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise GraphStylesError(f"{source}: the file must be a mapping")
    unknown = set(data) - set(SECTIONS)
    if unknown:
        raise GraphStylesError(f"{source}: unknown sections {sorted(unknown)}; use {SECTIONS}")
    other_color, other_label = _entry(
        data.get("other") or DEFAULT_OTHER, f"{source}: other", DEFAULT_OTHER["label"]
    )
    return GraphStyles(
        instances=dict(_section(data, "instances", "instance", source)),
        prefixes=tuple(_section(data, "prefixes", "prefix", source)),
        classes=tuple(_section(data, "classes", "class", source)),
        other=Style("other", other_color, other_label, "other"),
    )


@lru_cache(maxsize=16)
def _load(path: str, _mtime_ns: int) -> GraphStyles:
    try:
        with open(path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise GraphStylesError(f"{path}: not valid YAML ({exc})") from exc
    return parse_graph_styles(data, path)


def load_graph_styles(path: str = "") -> GraphStyles:
    """The styles from ``path`` (the built-in DDB-EDM styles when empty), re-read when changed."""
    file = Path(path) if path else BUILTIN_STYLES
    try:
        mtime = file.stat().st_mtime_ns
    except OSError as exc:
        raise GraphStylesError(f"graph styles file {file} not readable ({exc.strerror})") from exc
    return _load(str(file), mtime)
