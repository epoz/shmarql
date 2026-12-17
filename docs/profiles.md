# SPARQL profiles

Backend triplestores are listed in the YAML file named by `PROFILES_PATH`. Each
entry is a *profile*:

```yaml
default: wikidata              # served at /sparql (name, key or endpoint address)
display: {}                    # global entity-viewer settings, optional
profiles:
  - name: wikidata             # used in the UI and in data stories (kg="wikidata")
    title: Wikidata
    description: The Wikidata Query Service
    endpoint: https://query.wikidata.org/sparql
    headers: {User-Agent: "my-site/1.0 (me@example.org)"}
    timeout: 20
    allow_update: false        # proxy SPARQL Update requests? (default: no)
    uri_prefixes:              # entity URIs that belong to this profile
      - http://www.wikidata.org/entity/
    display:                   # per-profile entity-viewer settings, optional
      show_inverse_relations: false
    sparnatural: shapes/wikidata.ttl  # story editor: visual query builder config, optional
    graph_explorer: {}         # story editor: Graph Explorer settings, optional
```

## Keys

Every profile is keyed by a hash of its endpoint address (the first 12 hex
characters of the SHA-256 of the URL). The key is stable as long as the address
doesn't change, does not reveal the upstream address, and is used in URLs:

- `/sparql/<key>` — SPARQL 1.1 protocol endpoint (GET and POST) proxied to the profile
- `/query?profile=<key>` — the query editor with that profile selected; with a single
  configured profile there is no picker to show, the default profile is used
- `/entity?uri=…&profile=<key>` — the entity viewer
- `/spo?s=…&p=…&o=…&profile=<key>` — the knowledge graph browser; with a single configured
  profile there is no picker to show, the default profile is used

List the keys with `uv run shmarql profiles` or `GET /api/profiles`.

## The default endpoint

`/sparql` proxies to the default profile: `ENDPOINT` if set, otherwise the `default:`
entry of the YAML file, otherwise the first profile.

With `ENDPOINT` set to a profile address — e.g.

```shell
ENDPOINT=https://query.wikidata.org/sparql
```

the profile with that endpoint address becomes the default served at `/sparql` and
the default used for queries. Because every query without an explicit profile — the
`/sparql` proxy itself, the query editor, the entity viewer and the data stories — goes
through the default profile, this is all it takes to point a site at one backend.

When no profiles are configured at all (no `profiles:` entries in the profiles file, or no
file at all), setting `ENDPOINT` adds a single new profile for that backend, as if it was
declared in the profiles YAML file, and makes it the default. The query window then works
out of the box.

## Entity viewer settings

The `display` mappings accept the settings of
`src/shmarql/entity/settings.py` (ported from ldview), e.g. `namespaces`,
`label_predicates`, `description_predicates`, `image_predicates`,
`coordinate_paths`, `predicate_groups`, `construct_query`, `browse_query`,
`skolem_uri_pattern`, `max_inverse_subjects`, `show_inverse_relations`, `fetch_images`,
`default_entity_view`.

`label_predicates` lists the properties that give a resource's label, in priority order
(default: `skos:prefLabel`, `rdfs:label`, `dcterms:title`, `dc:title`, `schema:name`,
`foaf:name`, `skos:altLabel`). Language tags in ISO 639-2 (`ger`, `deu`, `eng`, …) count as
their ISO 639-1 code; add your data's language to `fallback_languages` (e.g. `[de, mul, en]`)
to prefer it after the UI language. A resource without a label but with begin/end values gets
"begin–end" (or one value when both are equal) from `date_range_predicates`, by default
`{begin: [edm:begin], end: [edm:end]}` as full IRIs.

### Graph browser query

The same `display` settings apply to the /spo graph browser (the "Browse" page). By default
the browser queries `?s ?p ?o` with one FILTER per provided position and fetches the object
labels through OPTIONAL joins; on a really large store that is too slow. Set `browse_query`
to a query template to use a different SPARQL query, replacing the default query
entirely. The `{s}`, `{p}` and `{o}` placeholders are replaced by the FILTER clause of the
corresponding position (nothing if that position is not filtered):

```yaml
display:
  browse_query: |
    SELECT ?s ?p ?o
    WHERE {
      ?s ?p ?o .
      {s}
      {p}
      {o}
    }
    LIMIT 999
```

To keep the default query but drop the object label lookups, set `label_predicates: []`.

### Graph view

The **Graph** tab of the entity page draws the entity's neighbourhood from
`/entity/graph.json`. These `display` settings shape it:

| Setting | Default | Meaning |
| --- | --- | --- |
| `show_graph_view` | `true` | Show the Graph tab (and serve its JSON) |
| `default_entity_view` | `table` | Which tab the /entity page opens on by default: `table` or `graph`. Per request it can be overridden with `?view=table` or `?view=graph` on the /entity URI |
| `graph_include_predicates` | `[]` (all) | Predicates of the edges that start or end at the entity; edges inside a blank-node subtree follow the edge into the subtree |
| `graph_exclude_predicates` | `rdf:type` and the image predicates | Never drawn as edges, at any depth; types are shown on the nodes |
| `graph_include_inverse` | `true` | Also draw incoming links (directly or through one or two blank nodes) |
| `graph_max_edges_per_predicate` | `25` | Edges per subject and predicate for the page's entity; the rest becomes one "+N" node |
| `graph_expand_edges_per_predicate` | `5` | The same for a node expanded by clicking it, and how many more a click on a "+N" node shows |
| `graph_max_nodes` | `200` | Nodes per response, i.e. per expansion |
| `graph_max_total_nodes` | `1000` | Nodes in the browser across all expansions; past this, expanding stops until **Reset** |
| `graph_literal_max_length` | `60` | Longer literal values are shortened in the node label |
| `graph_edge_labels` | `hover` | Property names on edges: `hover` (the hovered or selected node's edges only) or `always` |
| `graph_styles` | built-in DDB-EDM styles | YAML file with node colours and legend labels (below); relative to the profiles file |

```yaml
display:
  graph_include_predicates:
    - http://www.cidoc-crm.org/cidoc-crm/P108i_was_produced_by
    - http://schema.org/creator
  graph_max_edges_per_predicate: 10
```

#### Node colours: the styles file

`graph_styles` names a YAML file that colours resources by class, by single IRI or by IRI
prefix, and labels them in the legend. Without it, the built-in DDB-EDM styles
(`src/shmarql/entity/graph-styles.edm.yaml`) apply; a profile's file replaces them entirely.

```yaml
classes:                  # rdf:type classes; the order is the priority
  http://www.europeana.eu/schemas/edm/ProvidedCHO: {color: "#9d1f3d", label: Cultural heritage object}
  http://www.europeana.eu/schemas/edm/Agent:       {color: "#b374aa", label: Agent}
  http://www.europeana.eu/schemas/edm/WebResource: {color: "#6262a5", label: Web resource, shape: round-rectangle}
instances:                # single resources; win over everything else
  http://d-nb.info/gnd/118540238: {color: "#54a24b", label: Goethe}
prefixes:                 # resources whose IRI starts with the prefix; the longest wins
  http://d-nb.info/gnd/: {color: "#50807d", label: GND}
other: {color: "#6262a5", label: Other resource, hollow: true}
```

A resource gets the style of its IRI, else of the longest matching prefix, else of its first
class in `classes` order, else `other`. Colours are `#rrggbb`; a label defaults to the IRI.
Optional `shape` is one of `ellipse` (default), `round-rectangle`, `rectangle`, `hexagon`,
`diamond`, `triangle`; `hollow: true` draws a ring in the colour around a white fill. Shapes tell
classes apart that share a colour.
The current entity always keeps its blue dot with a yellow ring; literals (black), blank nodes
(grey) and "+N" nodes have fixed styles. The legend shows only what is on screen. A malformed
file makes `/entity/graph.json` answer 500 with the file and the problem; the file is read again
when it changes.

## Story editor settings

The [story editor](datastories.md#writing-stories-in-the-editor) lists every
profile as a knowledge graph, identified by its `name`.

- `sparnatural` — a [Sparnatural](https://sparnatural.eu/) configuration (SHACL
  in Turtle), relative to the profiles file. It enables the *Visual Query Builder*
  of the editor's query nodes for this profile.
- `graph_explorer` — overrides for the editor's Graph Explorer node, using LODEON's
  setting names: `labelProperties`, `descriptionProperties`, `typeProperties`,
  `defaultDirection` (`outgoing`, `incoming`, `both`), `defaultDepth`, `maxDepth`,
  `maxNodes`, `maxEdgesPerNode`, `includeLiterals`, `includeBlankNodes`,
  `showPredicateLabels`, `showTypes`, `defaultColorScheme`, `colorSchemes`,
  `nodePopup`. Label and description properties default to the profile's `display`
  settings.
