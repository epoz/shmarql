"""Tiny i18n layer for the UI (ported from ldview's ``i18n.py``)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable

log = logging.getLogger("shmarql.i18n")

TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {
        "menu.docs": "Docs",
        "menu.query": "Query",
        "menu.spo": "Browse",
        "menu.entity": "Entity",
        "menu.editor": "Story editor",
        "menu.tokens": "Tokens",
        "download.label": "Download as:",
        "inverse_relations.heading": "Inverse relations",
        "inverse_relations.all": "show all {count} in the query editor",
        "error.not_found": "Resource not found: {error}",
        "error.internal": "Internal server error: {error}",
        "error.no_profile": "No SPARQL profile is configured for this resource",
        "data_source.label": "data from SPARQL profile:",
        "wkt.hint": "see map — or expand",
        "graph.tab_table": "Table",
        "graph.tab_graph": "Graph",
        "graph.show_blank": "Show blank nodes",
        "graph.show_literals": "Show literals",
        "graph.show_all_literals": "…also of expanded nodes",
        "graph.tidy": "Tidy up",
        "graph.export": "Export PNG",
        "graph.fit": "Fit",
        "graph.reset": "Reset",
        "graph.more_label": "+{count} nodes",
        "graph.legend_more": "More nodes (click to show)",
        "graph.more_page": "Click the bubble to show the next {count}.",
        "graph.legend": "Legend",
        "graph.legend_centre": "Current entity",
        "graph.legend_expandable": "Click to expand (halo)",
        "graph.total_limit": "The graph holds its maximum of {max} nodes: reset it to explore elsewhere.",
        "graph.hint": "Click a resource to add its first neighbours, or a +N bubble to show more; double-click to open its page. Dashed edges pass through blank nodes.",
        "graph.loading": "Loading…",
        "graph.error": "Could not load the graph:",
        "graph.limit": "Node limit reached: not all neighbours are shown.",
        "graph.open": "Open entity page",
        "graph.more": "{count} more not shown; the entity page lists them all.",
        "graph.kind_uri": "Resource",
        "graph.kind_blank": "Blank node",
        "graph.kind_literal": "Literal",
        "graph.kind_more": "More",
        "graph.select_hint": "Select a node for details.",
        "entity.lookup": "Look up an entity URI",
        "entity.lookup_button": "View",
        "query.profile": "Profile",
        "query.profile_placeholder": "Type to choose a SPARQL profile…",
        "query.run": "Run query",
        "query.running": "Running…",
        "query.results": "Results",
        "query.source": "Query source",
        "query.share": "Share as SPARQL query",
        "query.no_profiles": "No SPARQL profiles are configured.",
        "query.rows": "{count} rows",
        "spo.no_results": "No matching triples.",
        "spo.subject": "Subject",
        "spo.predicate": "Predicate",
        "spo.object": "Object",
        "spo.as_subject": "Show as subject",
        "spo.as_predicate": "Show as predicate",
        "spo.as_object": "Show as object",
        "auth.login": "Login",
        "auth.logout": "Logout",
        "auth.username": "Username",
        "auth.password": "Password",
    },
    "nl": {
        "menu.docs": "Documentatie",
        "menu.query": "Query",
        "menu.spo": "Bladeren",
        "menu.entity": "Entiteit",
        "menu.editor": "Verhaleneditor",
        "menu.tokens": "Tokens",
        "download.label": "Opslaan als:",
        "inverse_relations.heading": "Inkomende links",
        "inverse_relations.all": "toon alle {count} in de query-editor",
        "error.not_found": "Bron niet gevonden: {error}",
        "error.internal": "Interne serverfout: {error}",
        "error.no_profile": "Er is geen SPARQL-profiel geconfigureerd voor deze bron",
        "data_source.label": "data van SPARQL-profiel:",
        "wkt.hint": "zie kaart — of klap open",
        "graph.tab_table": "Tabel",
        "graph.tab_graph": "Graaf",
        "graph.show_blank": "Toon blanco knopen",
        "graph.show_literals": "Toon literals",
        "graph.show_all_literals": "…ook van uitgebreide knopen",
        "graph.tidy": "Opruimen",
        "graph.export": "Exporteer PNG",
        "graph.fit": "Passend",
        "graph.reset": "Opnieuw",
        "graph.more_label": "+{count} knopen",
        "graph.legend_more": "Meer knopen (klik om te tonen)",
        "graph.more_page": "Klik op de bel om de volgende {count} te tonen.",
        "graph.legend": "Legenda",
        "graph.legend_centre": "Huidige entiteit",
        "graph.legend_expandable": "Klik om uit te breiden (halo)",
        "graph.total_limit": "De graaf bevat het maximum van {max} knopen: begin opnieuw om elders te verkennen.",
        "graph.hint": "Klik op een bron om de eerste buren toe te voegen, of op een +N-bel om meer te tonen; dubbelklik om de pagina te openen. Gestippelde lijnen lopen via blanco knopen.",
        "graph.loading": "Laden…",
        "graph.error": "De graaf kon niet worden geladen:",
        "graph.limit": "Maximaal aantal knopen bereikt: niet alle buren worden getoond.",
        "graph.open": "Open entiteitpagina",
        "graph.more": "Nog {count} niet getoond; de entiteitpagina toont ze allemaal.",
        "graph.kind_uri": "Bron",
        "graph.kind_blank": "Blanco knoop",
        "graph.kind_literal": "Literal",
        "graph.kind_more": "Meer",
        "graph.select_hint": "Selecteer een knoop voor details.",
        "entity.lookup": "Zoek een entiteit-URI op",
        "entity.lookup_button": "Bekijk",
        "query.profile": "Profiel",
        "query.profile_placeholder": "Typ om een SPARQL-profiel te kiezen…",
        "query.run": "Voer query uit",
        "query.running": "Bezig…",
        "query.results": "Resultaten",
        "query.source": "Query bron",
        "query.share": "Deel deze pagina als SPARQL-query",
        "query.no_profiles": "Er zijn geen SPARQL-profielen geconfigureerd.",
        "query.rows": "{count} rijen",
        "spo.no_results": "Geen overeenkomende triples.",
        "spo.subject": "Onderwerp",
        "spo.predicate": "Predicaat",
        "spo.object": "Object",
        "spo.as_subject": "Toon als onderwerp",
        "spo.as_predicate": "Toon als predicaat",
        "spo.as_object": "Toon als object",
        "auth.login": "Inloggen",
        "auth.logout": "Uitloggen",
        "auth.username": "Gebruikersnaam",
        "auth.password": "Wachtwoord",
    },
}


def preferred_language(accept_language: str | None, supported: Iterable[str], default: str) -> str:
    """Pick the best supported language from an ``Accept-Language`` header."""
    supported = list(supported)
    if not accept_language:
        return default
    languages: list[tuple[str, float]] = []
    for entry in accept_language.split(","):
        parts = entry.strip().split(";")
        lang = parts[0].strip().lower().split("-")[0]
        quality = 1.0
        for part in parts[1:]:
            part = part.strip()
            if part.startswith("q="):
                try:
                    quality = float(part[2:])
                except ValueError:
                    quality = 1.0
        if lang:
            languages.append((lang, quality))
    languages.sort(key=lambda x: x[1], reverse=True)
    for lang, _q in languages:
        if lang in supported:
            return lang
    return default


def translator(lang: str, default: str = "en") -> Callable[..., str]:
    """Return a ``_(key, **kwargs)`` function bound to ``lang``."""

    def translate(key: str, **kwargs: object) -> str:
        text = TRANSLATIONS.get(lang, {}).get(key)
        if text is None:
            text = TRANSLATIONS.get(default, {}).get(key)
        if text is None:
            log.debug("Missing translation for key %s", key)
            text = key
        if kwargs:
            try:
                text = text.format(**kwargs)
            except (KeyError, IndexError):
                log.warning("Missing format argument for %s", key)
        return text

    return translate
