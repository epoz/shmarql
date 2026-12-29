# 2026-12-29

## Added

- MCP support

- Add Oauth and tokens for MCPs

# 2026-12-21

## Added

- Add Hugo-style shortcodes feature to Markdown pages


# 2026-12-16

## Added

- The `/entity` page can open on the **Graph** tab by default with the new
  `default_entity_view` display setting (`table` or `graph`), configurable globally or
  per profile under the `display:` mapping. A single request can override it with
  `?view=table` or `?view=graph` on the `/entity` URI; without any configuration the
  page keeps opening on the table tab.

## Changed

- On the `/spo` graph browser, the default browse query now also fetches the labels of the                                                                                               │
  entities in the subject (`?s`) position, and renders them one per line inside the subject                                                                                              │
  cell, the same way the object (`?o`) labels are shown in the object cell.

# 2026-12-14

## Changed

- Bring back thge support for # shmarql-* comments in the sparql queries to generate charts quickly. 
  Supported in both the query and docs views.

 
# 2026-12-08

## Added

- Jupyter Notebook (`.ipynb`) files below `DOCS_PATH` are documentation pages, like
  Markdown files: `guide/demo.ipynb` → `/guide/demo`, and `/guide/demo.ipynb`
  redirects to `/guide/demo`. Notebooks are listed in the navigation and rendered
  to HTML (markdown cells as on Markdown pages, code cells with Pygments syntax
  highlighting, outputs shown next to the input). Links to `.ipynb` files are
  rewritten to the clean URLs, and a notebook can be made viewable without a login
  with top-level `"access": "public"`.

# 2026-12-07

## Added

- The `/spo` graph browser (the "Browse" page) can use a different SPARQL query per profile
  with the new `browse_query` display setting (global or per profile), like the entity
  viewer's `construct_query`. The query is a template whose `{s}`, `{p}` and `{o}`
  placeholders are replaced by the FILTER clause of the position, so a store where the
  default query's object label lookups time out can use e.g. a plain `?s ?p ?o` query.

# 2026-12-04

## Added

- The entity page (`/entity?uri=…`) has a **Graph** tab next to the property tables: an
  interactive graph of the entity's neighbourhood (outgoing and incoming links, literals as
  black dots, blank nodes as light grey dots). Blank nodes are collapsed into path edges
  (`p1 › p2`) by default and can be shown with a toggle. Clicking a resource adds its
  neighbourhood; double-clicking opens its entity page. The data comes from
  `/entity/graph.json?uri=…`; the `graph_*` display settings (e.g.
  `graph_include_predicates`, `graph_max_edges_per_predicate`) shape it per profile, and
  `show_graph_view: false` turns it off. `graph_max_total_nodes` (1000) caps the nodes kept
  in the browser across expansions; **Reset** returns to the first view. Resources are
  coloured by class, single IRI or IRI prefix from a YAML styles file (`graph_styles`; built-in
  DDB-EDM styles by default), with a legend of what is on screen. Uses a vendored Cytoscape.js 3.30.4, loaded only
  when the tab is opened.

- Progressive disclosure in the graph view: a node expanded by clicking it shows the first
  `graph_expand_edges_per_predicate` (5) neighbours per property, and clicking a "+N" bubble
  shows the next 5 of that property (`/entity/graph.json?…&predicate=…&direction=out|in&offset=…`),
  so hubs no longer flood the view. The bubbles are a dot inside a ring in the colour
  of the node they belong to, labelled "+N nodes".
  While data loads, an hourglass badge sits on the canvas, the clicked node shows an
  hourglass before its label, and the pointer turns into the busy cursor.
  Nodes that do something when clicked (resources not yet expanded, "+N nodes" bubbles
  that can load more) have a soft halo in their own colour, stronger on hover, with a hand
  cursor; literals, blank nodes and expanded nodes have none.
  An expanded node glides outward, away from the page's entity, and its new neighbours fan
  out around it on the far side; the nodes already on screen keep their place.
  Edge labels show only for the hovered or selected node (`graph_edge_labels: always` shows
  them all), hovering a node fades everything but its direct neighbours, literals of expanded
  nodes stay hidden unless "…also of expanded nodes" is ticked, **Tidy up** re-lays out what
  is on screen, and **Export PNG** saves the whole graph.

## Fixed

- EDM and ORE IRIs are shortened to `edm:…` and `ore:…` (e.g. `edm:currentLocation`,
  `ore:Aggregation`): both prefixes are now built-in namespaces.

- Labels of linked resources (entity tables and graph view) are also looked up for non-HTTP
  IRIs such as `urn:edm:Place:…`, and ISO 639-2 language tags count as their ISO 639-1 code
  (`ger` and `deu` as `de`, `eng` as `en`, …) when choosing a label. A resource without a label
  in the preferred or fallback languages gets the label it has, whatever its tag, instead of
  none (one extra query for those resources only).
- Time spans and other resources without a label but with begin/end values are labelled
  "begin–end" (e.g. `1790–1832`, or `2018` when both are equal), from the new
  `date_range_predicates` setting (default `edm:begin` / `edm:end`).

# 2026-11-30

## Changed

- The site footer now lives in its own `footer.html` template, overridable through the `footer` block of the base template.

## Added

- The documentation pages now show the path of the Markdown file being rendered in the site footer.

# 2026-11-29

## Added

- The query page (`/query`) now offers a **Download** option on the results of a run: CSV,
  TSV or JSON (`?format=csv|tsv|json`); a CONSTRUCT query offers the RDF downloads of the graph
  browser (`?format=turtle|json-ld|xml`).

# 2026-11-27

## Changed

- The graph browser (`/spo?s=…&p=…&o=…`) also queries for labels of the item in the object position, 
  and shows them in the o column if found


# 2026-11-25

## Added

- The entity page (`/entity?uri=…`) now renders the small SPO links (subject, predicate, object)
  next to the main entity IRI at the top of the page, like the query results and the `/spo`
  graph browser: clicking an SPO link uses that value in a browse action.

- Return of the `SITE_URI` setting: the public base URL of the application. When set, a request path that
  matches no documentation page is resolved as an entity IRI (the path combined with the `SITE_URI`)
  and served through content negotiation: the default profile is asked with an `ASK` query whether
  that entity exists, HTML requests are redirected to the entity page (`/entity?uri=…`) and RDF
  requests (RDF/XML, Turtle, N-Triples or JSON-LD) get all triples of that entity serialized in the
  requested format.

## Changed

- When the editor user database is configured (with `USERS_DB_PATH`), the site now requires a
  login: all pages redirect to the **Login** page (`/login`) when the visitor is not logged in.
  Documentation pages (and the media of such pages) whose Markdown front matter sets
  `access: public` stay publicly accessible; all other documentation redirects to the login
  page.

- When only a single SPARQL profile is configured, the **Profile** selector is no longer shown
  on the query (`/query`) and knowledge graph browser (`/spo`) pages: it is unnecessary to pick
  one, and the default profile is used.

# 2026-11-24

## Changed

- The LODEON story editor now authenticates with username/password logins only: the
  `LODEON_EDITOR_TOKEN` configuration option and the static editor token login
  (`POST /api/auth/login`) are removed. Editor login is enabled by the editor users in the
  editor user database; Preview requires a login when enabled and Publish stays disabled
  until an editor logs in.

# 2026-11-23

## Added

- The graph browser (`/spo?s=…&p=…&o=…`) has the "Download as" links of the entity viewer:
  the browsed triples can be downloaded as Turtle, JSON-LD or RDF/XML via `?format=turtle|json-ld|xml`.
  The Turtle serialization uses the namespace prefixes defined for the profile.

# 2026-11-19

## Added

- The LODEON story editor login now also supports username/password (editor user database with
  bcrypt-hashed passwords; `POST /token` returns a signed, expiring JWT access token that the
  Preview and Publish endpoints accept as a bearer token). This mirrors the login handling of the
  IC server; the static editor token login (`LODEON_EDITOR_TOKEN` via `POST /api/auth/login`)
  keeps working.

# 2026-11-12

## Added

- Add pop-up hints to choose prefixes in query editor window

# 2026-11-10

## Changed

- The query results table shows IRIs in their shortened form (e.g. `schema:knows`) and offers
  SPO links next to them that open the value in the `/spo` graph browser.
- The query results table has an extra leading column with a running row number (starting at 1,
  in a smaller, lighter font than the results).

# 2026-11-05

## Added

- New graph browser route `/spo?s=…&p=…&o=…&profile=…`: browse the knowledge graph as one
  table of subject-predicate-object triples, with an optional filter per position that is
  turned into a SPARQL BGP with one `FILTER` per position.
- The knowledge graph browser (`/spo`) has a profile picker like the query page: pick the
  SPARQL profile to browse through the autocomplete, and the chosen profile is used for the
  browse query.


# 2026-10-30

## Changed

- The documentation navigation tree no longer expands all of its nodes automatically.
- Tree nodes that are not leaf nodes now show an open/close icon; the user can expand or
  collapse branches by clicking the icon, and browse the tree by clicking the nodes
  themselves.

## Added

- When the page being viewed is inside a hierarchy of notes, the left-hand navigation shows
  the path to the current page as a chain of opened tree nodes.

- Admonition blocks support in mkdocs-material style


# ......oO Major change, re-booting with help from clankers Oo........

# 2026-10-12

# ......oO Major change, re-booting with help from clankers Oo........

# 2026-07-03

## Removed

- Remove the FastHTML app, and go back to a plain FastAPI app. Still using the fasthtml.core for crate HTML elements, but these are renmdered to a FastAPI compatible Response.

- Remove the caching to sqlite file, and do cacheing via Redis

## Added

- Use a YASGUI fork https://github.com/Matdata-eu/Yasgui for the query editor

## Changed

- Go back to using Markdown files for the default UI

- Start preparing for the Zensical move from the mkdocs-material project

# 2025-10-29

## Changed

- Improved uv tweaks in Dockerfile

- Warn of missing WATCH_DOCS config if still used, and put back default ./src/site/index.md for a simple homepage if none provided by end-users

# 2025-10-27

## Changed

- Use the `lenient=true` flag for Oxigraph bulk_load calls when loading data from DATA_LOAD_PATHS

- Also allow loading of .trig files for named graphs

- Use prefixes declared in SPARQL queries in the result display pages

# 2025-10-21

## Added

- User management via an 'admin' account, which is created and set to a random password shown in console when server is started with an empty admin database first time.

# 2025-10-17

## Added

The config option ADMIN_DATABASE specifies a path to a sqlite database used for access management and general admin.
A new module `am.py` to handle access management and admin

# 2025-10-10

## Changed

### Major

- Remove the default mkdocs rendering of query and info pages, and switch to using MonsterUI.
  Still possible to make mkdocs(-material) sites using shmarql, but the default markdown rendering is now done with mistletoe.

## Removed

The WATCH_DOCS config option is superflous and removed

# 2025-06-26

## Added

- Add Mermaid charts support for docs to default mkdocs.yml

# 2025-06-04

## Changed

- Better support for `{MOUNT}sparql` endpoints to handle HTTP OPTIONS methods.
  These are done by third-party services that would like to call the SPARQL endpoint without actually executing a query, to check CORS support.

- Install Fizzysearch and Bikidata libraries from the Github repos while development is in flux, in stead of from PyPI. This will be reverted later to published packages once the interface settles down a bit more.

# 2025-05-14

## Added

- Map chart type added

- Support for BIKIDATA_DB, this allows fulltext and semantic search via the BIKIDATA DuckDb.

## Deprecated

- FTS_FILEPATH is deprecated. This is replaced by the BIKIDATA_DB path

- RDF2VEC_FILEPATH is deprecated. This is now replaced by the RDF2VEC boolean flag, and also requires the BIKIDATA_DB path to also be set.

# 2025-04-28

## Added

- Add a @papp to shmarfql namespace which comes from the prepend_route decorator in the ./src/ext.py file. This can be used to add new routes to apps which import shmarql as a module buit adds new functionality not present in the core shmarql app. This is useful for creating custom shmarql instances.

# 2025-04-24

## Added

- Add fabio, swirl and dcat default prefixes
- Add mkdocs-nfdi4culture to the installed packages in requirements.txt
- Show schema:logo, schema:image and schema:description as special cases in Resource view. Also take the http vs https problematics of schema.org into account
- Treat .owl path specified in DATA_LOAD_PATHS loaded as application/rdf+xml
- A new boolean config item WATCH_DOCS. When set to true, it monitors the ./docs directory for changes and rebuilds the documentation when a change is detected. This is useful for local development, but by default should be set to false in production environments.
- Plotly for charts integrated, driven by the comments in the SPARQL queries.
- Startup screen is now simpler, showing some statistics about the attached triplestore data. (and old docs moved to separate repo)

## Removed

- Remove the debug output of rewritten query on each execution
- The old documentation explaining what SHMARQL is and its configuration has been removed from the repository. It is now hosted in a separate repository at https://github.com/epoz/shmarql_site
- Disable the bikidata support for now, until the Fizzysearch port is completely done.

## Changed

- Make field links in Resource view internal links to another Resource view
- For fields with more than 50 data values in resource view, only show the first 50, and add button to show all.
- Increase the timeout to 180s when downloading data using DATA_LOAD_PATHS config, and also allow loading .nt.gz suffixed paths

# 2025-03-24

## Added

- Start using [scriv](https://scriv.readthedocs.io/) for changelog.

# 2024-05-15

## Changed

- bugfix for the XML serializations when queries are "application/sparql-results+xml"
- pin scipy==1.10.1 version due to deprecated methods in newer versions causing problems
- allow loading datafiles (.nt.gz and .ttl.gz) from DATA_LOAD_PATHS that are gzipped
- add locking to the FTS index creation
