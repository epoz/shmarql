"""Language-aware choice between label/description candidates."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from rdflib import Graph, Literal, URIRef
from rdflib.term import Node

# ISO 639-2 codes (bibliographic and terminology) found in library and archive data, mapped
# to the ISO 639-1 codes that browsers send; e.g. DDB-EDM tags most labels "ger" or "deu".
LANGUAGE_ALIASES: dict[str, str] = {
    "ger": "de", "deu": "de", "eng": "en", "dut": "nl", "nld": "nl", "fre": "fr", "fra": "fr",
    "ita": "it", "spa": "es", "lat": "la", "pol": "pl", "cze": "cs", "ces": "cs", "dan": "da",
    "swe": "sv", "nor": "no", "por": "pt", "rus": "ru", "gre": "el", "ell": "el", "hun": "hu",
}  # fmt: skip


def normalise_language(lang: str | None) -> str | None:
    """Lower-case ``lang`` and map an ISO 639-2 code to its ISO 639-1 code ("ger" -> "de")."""
    if not lang:
        return None
    lang = lang.lower()
    return LANGUAGE_ALIASES.get(lang, lang)


def language_variants(lang: str) -> list[str]:
    """``lang`` and every code that :func:`normalise_language` maps to the same language."""
    base = normalise_language(lang) or ""
    return [base, *sorted(code for code, target in LANGUAGE_ALIASES.items() if target == base)]


def pick_by_language(
    candidates: list[tuple],
    predicates: list[str],
    preferred_lang: str | None,
    fallback_languages: Sequence[str] = (),
) -> tuple | None:
    """Pick the best value from ``(predicate, lang, *value)`` tuples.

    Languages are tried in the order: preferred, untagged, ``fallback_languages``;
    within a language the predicate priority order decides. ISO 639-2 tags count as their
    ISO 639-1 code ("ger" as "de"). Without a match, the first candidate is returned.
    """
    lookup: dict[tuple[str, str | None], tuple] = {}
    for cand in candidates:
        lookup.setdefault((cand[0], normalise_language(cand[1])), cand[2:])
    languages: list[str | None] = []
    if preferred_lang:
        languages.append(normalise_language(preferred_lang))
    languages.append(None)
    languages.extend(normalise_language(lang) for lang in fallback_languages)
    for lang in languages:
        for pred in predicates:
            if (pred, lang) in lookup:
                return lookup[(pred, lang)]
    return candidates[0][2:] if candidates else None


def range_label(begins: Sequence[str], ends: Sequence[str]) -> str | None:
    """A label from begin/end values: "1790–1832", or "2018" when both are equal."""
    begin = min((b.strip() for b in begins if b.strip()), default="")
    end = max((e.strip() for e in ends if e.strip()), default="")
    if begin and end and begin != end:
        return f"{begin}–{end}"
    return begin or end or None


def best_label(
    graph: Graph,
    node: Node,
    label_predicates: Sequence[str],
    preferred_lang: str | None = None,
    fallback_languages: Sequence[str] = (),
    date_range: Mapping[str, Sequence[str]] | None = None,
) -> str | None:
    """The best label of ``node`` in ``graph``, honouring predicate and language priority.

    Without a label, ``date_range`` (``{"begin": [...], "end": [...]}`` predicates) gives one
    from the node's begin/end values, as for time spans.
    """
    candidates = []
    for pred in label_predicates:
        for obj in graph.objects(node, URIRef(pred)):
            lang = obj.language if isinstance(obj, Literal) else None
            candidates.append((pred, lang, str(obj)))
    picked = pick_by_language(
        candidates, list(label_predicates), preferred_lang, fallback_languages
    )
    if picked:
        return picked[0]
    if not date_range:
        return None

    def values(key: str) -> list[str]:
        preds = date_range.get(key, [])
        return [str(o) for p in preds for o in graph.objects(node, URIRef(p))]

    return range_label(values("begin"), values("end"))
