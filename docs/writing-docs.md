# Writing documentation

Every `*.md` file below `DOCS_PATH` becomes a page:

| File | URL |
|---|---|
| `index.md` | `/` |
| `guide.md` | `/guide` |
| `guide/index.md` | `/guide/` |

Every `*.ipynb` file is a page as well: `guide/demo.ipynb` → `/guide/demo`, and
`/guide/demo.ipynb` redirects to `/guide/demo`.

Links to other Markdown or Notebook files (`[setup](guide/setup.md)` or
`[demo](guide/demo.ipynb)`) are rewritten to these URLs, and other files
(images, downloads) are served as they are. The page title comes from a
`title:` in the YAML front matter or from the first `# Heading` (for a
notebook: its `name`/`title` metadata, else the first `# Heading` of its
markdown cells).

## Special Blocks for queries 

You can make SPARQL code blocks that execute immediately at page view  with the code-block type `shmarql`

```shmarql
select * where { ?s ?p ?o } limit 10
```

or if you make a block with type `sparql` it is just displayed
(but can be opened in the query editor with one click)

```sparql
select * where { ?s ?p ?o } limit 10
```


## Access

When the editor users are configured (editor user database set with `USERS_DB_PATH`),
the site asks visitors to log in before pages are served: requests that are not
authenticated are redirected to the **Login** page. A documentation page can opt
out by setting the `access` key of its YAML front matter to `public`:

```yaml
---
access: public
---
```

Public pages — and the media files they reference — are served without a login;
all other pages redirect to the login page.

## Shortcodes

Shortcodes let a page call a Python function from the Markdown source. They are
written with Hugo-style delimiters: `{{% name args %}}` (Markdown/raw) or
`{{< name args >}}` (HTML). A shortcode is only expanded when its name is
registered in the `SHORTCODES_PATH` YAML file; otherwise it is left as-is.

```yaml
# shortcodes.yaml
# name: import string of a Python callable ("module:attr" or "module.attr")
fig: shmarql.shortcodes:fig
```

```markdown
{{% fig assets/pic.png %}}
{{% fig assets/pic.png caption="A caption" %}}
```

The callable is invoked as `func(*positional, **named)` with the positional and
`key=value` arguments written in the tag; a paired shortcode (`{{% name %}}…{{% /name %}}`)
also receives its inner content as a `content` keyword argument. The returned
string is inserted into the Markdown source, so it can be Markdown or raw HTML.

```markdown
{{% badge "ready" color="green" %}}

{{% wrap %}}some **bold** text{{% /wrap %}}
```

## Hiding layout parts

A documentation page can opt out of parts of its layout by listing them in the
`hide` key of its YAML front matter:

```yaml
---
hide:
  - toc
  - doc-toc
---
```

The supported items are:

| Item | Hides |
|---|---|
| `toc` | the left-hand navigation sidebar (`docs-nav`) |
| `doc-toc` | the right-hand table of contents (`docs-toc`) |
| `fromindex` | the page itself from the left-hand navigation sidebar (`docs-nav`) |

The page is still rendered and reachable, it just drops those layout parts. A page
hidden `fromindex` is still rendered and reachable; it simply does not appear in
 the left-hand navigation tree. The
`hide` key may also be written as a single string (`hide: toc`) or a mapping
(`hide: { toc: true }`), and can carry other items later to hide further layout
parts.

The usual extensions are available: tables, footnotes, definition lists,
`attr_list`, `md_in_html`, syntax highlighting, task lists and the
`pymdownx.blocks` admonitions, details and tabs:

/// note | A note
Admonitions use the `///` block syntax.
///

/// tab | First
Tab one.
///

/// tab | Second
Tab two.
///

## Admonitions

Admonitions follow the Material for MkDocs syntax: a block starts with `!!!`,
followed by a single keyword used as a type qualifier, with the content of the
block on the next line, indented by four spaces:

```markdown
!!! note
    This is a note.
```

The title defaults to the type qualifier in titlecase (`Note` here), and can be
changed by adding a quoted string after the type qualifier. The quoted string
may contain any Markdown, including links and formatting:

```markdown
!!! abstract "Custom Title"
    Content here.
```

Adding an empty string directly after the type qualifier omits the title
(`!!! warning ""` here), which notably does not work for collapsible blocks.

Admonitions can be nested by indenting the admonition blocks of the desired ones.

Collapsible admonitions start with `???` instead of `!!!`, and render as an
expandable block with a small toggle; adding a `+` after the `???` token renders
the block expanded:

```markdown
??? tip
    Collapsible tip.

???+ danger
    Expanded danger.
```

Admonitions can also be rendered as inline blocks (e.g. for sidebars) by adding
the `inline` modifier, or `inline end` to place one to the right.

The supported type qualifiers are `note`, `abstract`, `info`, `tip`, `success`,
`question`, `warning`, `failure`, `danger`, `bug` and `quote`; unknown type
qualifiers fall back to the default type, `note`.
