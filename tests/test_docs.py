import json
import shutil

from fastapi.testclient import TestClient

from shmarql.docs_site import DocsSite
from shmarql.main import create_app
from shmarql.markdown_render import MarkdownRenderer, rewrite_md_link
from shmarql.web import TEMPLATES_DIR

from conftest import FIXTURES


def test_root_renders_index(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "<title>Test Home – Test Site</title>" in r.text
    assert '<h1 id="welcome">Welcome' in r.text
    # relative .md links are rewritten to clean URLs
    assert 'href="guide/"' in r.text
    assert 'href="guide/setup"' in r.text


def test_navigation_sidebar(client):
    r = client.get("/guide/setup")
    assert r.status_code == 200
    assert 'class="docs-nav"' in r.text
    assert '<a href="/guide/">Guide</a>' in r.text
    assert '<a href="/guide/setup">Setup</a>' in r.text
    assert '<a href="/story/demo/">Demo Story</a>' in r.text
    # table of contents for the headings on the page
    assert '<a href="#install">Install</a>' in r.text


def test_hide_toc_omits_navigation_sidebar(settings, registry, endpoint, tmp_path):
    """Front matter ``hide: [toc]`` drops the left-hand ``docs-nav`` sidebar."""
    docs = tmp_path / "docs"
    shutil.copytree(FIXTURES / "docs", docs)
    (docs / "hidden.md").write_text(
        "---\nhide:\n  - toc\n---\n# Hidden\n", encoding="utf-8"
    )
    settings.docs_path = docs
    app = create_app(settings=settings, registry=registry, transport=endpoint.transport)
    with TestClient(app) as c:
        r = c.get("/hidden")
        assert r.status_code == 200
        assert 'class="docs-nav"' not in r.text
        # the page itself is still rendered
        assert '<h1 id="hidden">Hidden' in r.text
        # a page without the front matter keeps the sidebar
        assert 'class="docs-nav"' in c.get("/guide/setup").text


def test_hide_toc_accepts_notebook(settings, registry, endpoint, tmp_path):
    """A notebook with top-level ``hide: [toc]`` drops the sidebar too."""
    docs = tmp_path / "docs"
    shutil.copytree(FIXTURES / "docs", docs)
    (docs / "hidden.ipynb").write_text(
        json.dumps({"hide": ["toc"], "cells": [], "metadata": {}}), encoding="utf-8"
    )
    settings.docs_path = docs
    app = create_app(settings=settings, registry=registry, transport=endpoint.transport)
    with TestClient(app) as c:
        r = c.get("/hidden")
        assert r.status_code == 200
        assert 'class="docs-nav"' not in r.text


def test_hide_toc_accepts_single_string_and_mapping(settings, registry, endpoint, tmp_path):
    """``hide`` may be a single string or a mapping as well."""
    docs = tmp_path / "docs"
    shutil.copytree(FIXTURES / "docs", docs)
    (docs / "a.md").write_text("---\nhide: toc\n---\n# A\n", encoding="utf-8")
    (docs / "b.md").write_text("---\nhide:\n  toc: true\n---\n# B\n", encoding="utf-8")
    settings.docs_path = docs
    app = create_app(settings=settings, registry=registry, transport=endpoint.transport)
    with TestClient(app) as c:
        assert 'class="docs-nav"' not in c.get("/a").text
        assert 'class="docs-nav"' not in c.get("/b").text


def test_hide_fromindex_omits_page_from_navigation(settings, registry, endpoint, tmp_path):
    """Front matter ``hide: [fromindex]`` drops the page from the left-hand ``docs-nav`` tree,
    while the page itself is still rendered and reachable."""
    docs = tmp_path / "docs"
    shutil.copytree(FIXTURES / "docs", docs)
    (docs / "hidden.md").write_text(
        "---\nhide:\n  - fromindex\n---\n# Hidden\n", encoding="utf-8"
    )
    settings.docs_path = docs
    app = create_app(settings=settings, registry=registry, transport=endpoint.transport)
    with TestClient(app) as c:
        # the page is still served ...
        r = c.get("/hidden")
        assert r.status_code == 200
        assert '<h1 id="hidden">Hidden' in r.text
        # ... but it does not appear in the navigation sidebar on other pages
        assert '<a href="/hidden">Hidden</a>' not in c.get("/").text
        assert '<a href="/hidden">Hidden</a>' not in c.get("/guide/setup").text


def test_hide_fromindex_accepts_single_string_and_mapping(settings, registry, endpoint, tmp_path):
    """``hide: fromindex`` and ``hide: { fromindex: true }`` hide a page too."""
    docs = tmp_path / "docs"
    shutil.copytree(FIXTURES / "docs", docs)
    (docs / "a.md").write_text("---\nhide: fromindex\n---\n# A\n", encoding="utf-8")
    (docs / "b.md").write_text("---\nhide:\n  fromindex: true\n---\n# B\n", encoding="utf-8")
    settings.docs_path = docs
    app = create_app(settings=settings, registry=registry, transport=endpoint.transport)
    with TestClient(app) as c:
        assert '<a href="/a">A</a>' not in c.get("/").text
        assert '<a href="/b">B</a>' not in c.get("/").text
        assert '<h1 id="a">A' in c.get("/a").text
        assert '<h1 id="b">B' in c.get("/b").text


def test_hide_fromindex_accepts_notebook(settings, registry, endpoint, tmp_path):
    """A notebook with top-level ``hide: [fromindex]`` is dropped from the tree too."""
    docs = tmp_path / "docs"
    shutil.copytree(FIXTURES / "docs", docs)
    (docs / "hidden.ipynb").write_text(
        json.dumps({"hide": ["fromindex"], "cells": [], "metadata": {"name": "Hidden"}}),
        encoding="utf-8",
    )
    settings.docs_path = docs
    app = create_app(settings=settings, registry=registry, transport=endpoint.transport)
    with TestClient(app) as c:
        assert '<a href="/hidden">Hidden</a>' not in c.get("/").text
        assert r'class="docs-nav"' in c.get("/guide/setup").text


def test_hide_fromindex_hides_directory_section(settings, registry, endpoint, tmp_path):
    """A directory whose index page is hidden ``fromindex`` drops its whole section."""
    docs = tmp_path / "docs"
    shutil.copytree(FIXTURES / "docs", docs)
    (docs / "secret").mkdir()
    (docs / "secret" / "index.md").write_text(
        "---\nhide:\n  - fromindex\n---\n# Secret\n\n## One\n", encoding="utf-8"
    )
    (docs / "secret" / "deep.md").write_text("# Deep\n", encoding="utf-8")
    settings.docs_path = docs
    app = create_app(settings=settings, registry=registry, transport=endpoint.transport)
    with TestClient(app) as c:
        assert '<a href="/secret/">Secret</a>' not in c.get("/").text
        assert '<a href="/secret/deep">Deep</a>' not in c.get("/").text
        # the pages are still reachable
        assert '<h1 id="secret">Secret' in c.get("/secret/").text
        assert '<h1 id="deep">Deep' in c.get("/secret/deep").text


def test_hide_doc_toc_omits_right_toc(settings, registry, endpoint, tmp_path):
    """Front matter ``hide: [doc-toc]`` drops the right-hand ``docs-toc`` pane."""
    docs = tmp_path / "docs"
    shutil.copytree(FIXTURES / "docs", docs)
    (docs / "hidden.md").write_text(
        "---\nhide:\n  - doc-toc\n---\n# Hidden\n\n## One\n\n## Two\n",
        encoding="utf-8",
    )
    settings.docs_path = docs
    app = create_app(settings=settings, registry=registry, transport=endpoint.transport)
    with TestClient(app) as c:
        r = c.get("/hidden")
        assert r.status_code == 200
        assert 'class="docs-toc"' not in r.text
        # the left-hand navigation sidebar is still shown
        assert 'class="docs-nav"' in r.text
        # a page without the front matter keeps the right-hand TOC
        assert 'class="docs-toc"' in c.get("/guide/setup").text


def test_navigation_tree_is_collapsible(client):
    r = client.get("/")
    assert r.status_code == 200
    assert '<button class="nav-toggle"' in r.text
    assert 'aria-expanded="false"' in r.text
    assert '<span class="nav-toggle-icon" aria-hidden="true">▸</span>' in r.text
    # nothing is expanded automatically on the home page
    assert '<li class=" open">' not in r.text


def test_navigation_tree_opens_current_path(client):
    r = client.get("/guide/setup")
    assert r.status_code == 200
    # the branch leading to the current page is open ...
    assert '<li class="nav-section open">' in r.text
    assert 'aria-expanded="true"' in r.text
    assert '<span class="nav-toggle-icon" aria-hidden="true">▾</span>' in r.text
    # ... and the current page is highlighted
    assert '<li class=" active open">' in r.text


def test_navigation_tree_opens_current_path_for_deep_pages(client):
    r = client.get("/story/demo/")
    assert r.status_code == 200
    assert '<li class="nav-section open">' in r.text


def test_hides_helper():
    """RenderedPage.hides reads the ``hide`` front matter."""
    page = MarkdownRenderer().render("---\nhide:\n  - toc\n  - doc-toc\n---\n# X\n")
    assert page.hides("toc") is True
    assert page.hides("doc-toc") is True
    assert page.hides("nav") is False
    page = MarkdownRenderer().render("# X\n")
    assert page.hides("toc") is False
    assert page.hides("doc-toc") is False


def test_docs_site_nav_opens_current_path():
    site = DocsSite(FIXTURES / "docs")
    assert site.nav()[0].is_open is False
    nav = site.nav("/guide/setup")
    assert nav[1].is_open is True
    assert nav[1].children[0].is_open is True
    nav = site.nav("/story/demo/")
    assert nav[2].is_open is True
    assert nav[2].children[0].is_open is True


# -- admonitions ---------------------------------------------------------------------------------
def test_admonition_renders_static_block():
    page = MarkdownRenderer().render("!!! note\n    This is a note.\n")
    assert '<div class="admonition note">' in page.html
    assert '<p class="admonition-title">Note</p>' in page.html
    assert "<p>This is a note.</p>" in page.html


def test_admonition_renders_custom_title():
    page = MarkdownRenderer().render('!!! abstract "Custom Title"\n    Content here.\n')
    assert '<div class="admonition abstract">' in page.html
    assert '<p class="admonition-title">Custom Title</p>' in page.html


def test_admonition_without_title():
    page = MarkdownRenderer().render('!!! warning ""\n    No title.\n')
    assert '<div class="admonition warning">' in page.html
    assert "admonition-title" not in page.html
    assert "<p>No title.</p>" in page.html


def test_admonition_multiparagraph_content():
    page = MarkdownRenderer().render("!!! note\n    First para.\n\n    Second para.\n")
    assert page.html.count("<p>") >= 2
    assert "First para." in page.html
    assert "Second para." in page.html


def test_admonition_renders_collapsible():
    page = MarkdownRenderer().render("??? tip\n    Collapsible tip.\n")
    assert '<details class="admonition tip">' in page.html
    assert '<summary class="admonition-title">Tip</summary>' in page.html
    assert "<p>Collapsible tip.</p>" in page.html


def test_admonition_renders_expanded_collapsible():
    page = MarkdownRenderer().render("???+ danger\n    Expanded danger.\n")
    assert '<details class="admonition danger" open="open">' in page.html
    assert "<p>Expanded danger.</p>" in page.html


def test_admonition_allows_blank_line_before_content():
    page = MarkdownRenderer().render("!!! note\n\n    This is a note.\n")
    assert '<div class="admonition note">' in page.html
    assert '<p class="admonition-title">Note</p>' in page.html
    assert "<p>This is a note.</p>" in page.html
    assert "<pre" not in page.html


def test_admonition_unknown_type_falls_back_to_note():
    page = MarkdownRenderer().render("!!! futuristic\n    Falls back to note.\n")
    assert '<div class="admonition note">' in page.html
    assert '<p class="admonition-title">Note</p>' in page.html


def test_redirects(client):
    r = client.get("/guide", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/guide/"
    r = client.get("/guide/setup.md", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/guide/setup"
    r = client.get("/guide/index.md", follow_redirects=False)
    assert r.headers["location"] == "/guide/"


def test_static_files_from_docs(client):
    r = client.get("/story/demo/assets/pic.png")
    assert r.status_code == 200
    assert r.content.startswith(b"\x89PNG")


def test_missing_and_traversal(client):
    assert client.get("/nope").status_code == 404
    assert client.get("/guide/nope/").status_code == 404
    assert client.get("/../conftest.py").status_code == 404
    assert client.get("/%2e%2e/conftest.py").status_code == 404
    assert client.get("/.hidden").status_code == 404


def test_sparql_code_blocks_get_highlighting(client):
    r = client.get("/")
    assert "language-sparql" in r.text
    assert "/static/js/docs.js" in r.text


def test_plain_docs_do_not_load_lodeon_runtime(client):
    assert "lodeon/scripts/runtime.js" not in client.get("/").text


def test_no_docs_directory_shows_home(settings, registry, endpoint, tmp_path):
    settings.docs_path = tmp_path / "nodocs"
    app = create_app(settings, registry, transport=endpoint.transport)
    with TestClient(app) as c:
        r = c.get("/")
        assert r.status_code == 200
        assert "SPARQL profiles" in r.text
        assert "Main store" in r.text
        assert c.get("/something").status_code == 404


def test_rewrite_md_link():
    assert rewrite_md_link("page.md") == "page"
    assert rewrite_md_link("dir/index.md#x") == "dir/#x"
    assert rewrite_md_link("index.md") == "./"
    assert rewrite_md_link("../README.md") == "../"
    assert rewrite_md_link("https://example.org/a.md") == "https://example.org/a.md"
    assert rewrite_md_link("image.png") == "image.png"


# -- Jupyter Notebooks -------------------------------------------------------------------------
def test_notebook_renders_as_html_page(client):
    r = client.get("/guide/walkthrough")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    # the notebook title (metadata name) and its content are rendered
    assert "Walkthrough" in r.text
    assert "hello from the notebook" in r.text
    assert '<div class="notebook-cell' in r.text
    # the notebook is in the navigation, at its clean URL
    assert '<a href="/guide/walkthrough">Walkthrough</a>' in r.text
    # The docs footer shows the notebook source file being rendered.
    assert '<span class="site-footer-source">guide/walkthrough.ipynb</span>' in r.text


def test_notebook_extension_redirects(client):
    r = client.get("/guide/walkthrough.ipynb", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/guide/walkthrough"


def test_index_links_to_notebooks_are_rewritten(client):
    r = client.get("/")
    assert 'href="guide/walkthrough"' in r.text


def test_rewrite_md_link_handles_ipynb():
    assert rewrite_md_link("page.ipynb") == "page"
    assert rewrite_md_link("dir/index.ipynb#x") == "dir/#x"
    assert rewrite_md_link("index.ipynb") == "./"


def test_docs_site_titles_and_urls():
    site = DocsSite(FIXTURES / "docs")
    assert site.title_of(FIXTURES / "docs" / "index.md") == "Test Home"
    assert site.title_of(FIXTURES / "docs" / "guide" / "setup.md") == "Setup"
    assert site.url_of(FIXTURES / "docs" / "guide" / "index.md") == "/guide/"
    assert site.url_of(FIXTURES / "docs" / "guide" / "setup.md") == "/guide/setup"


# -- footer ---------------------------------------------------------------------------------------
def test_footer_is_part_of_the_overridable_partial():
    """The footer markup lives in its own template, overridable through a base template block."""
    base = (TEMPLATES_DIR / "base.html").read_text(encoding="utf-8")
    footer = (TEMPLATES_DIR / "footer.html").read_text(encoding="utf-8")
    assert "{% block footer %}" in base and '{% include "footer.html" %}' in base
    assert "site-footer" in footer and "site-footer" not in base


def test_docs_footer_shows_the_source_markdown_file_being_rendered(client):
    r = client.get("/guide/setup")
    assert r.status_code == 200
    assert '<footer class="site-footer">' in r.text
    assert '<span class="site-footer-source">guide/setup.md</span>' in r.text
    # The documentation home page is the docs root index, and shows its source file as well.
    assert '<span class="site-footer-source">index.md</span>' in client.get("/").text


def test_footer_has_no_source_entry_outside_of_the_markdown_docs(client):
    assert "site-footer-source" not in client.get("/query").text


# -- Entity content negotiation via the catch-all path -------------------------------------
def _app_with_site_uri(settings, registry, endpoint, site_uri: str):
    settings.site_uri = site_uri
    return create_app(settings, registry, transport=endpoint.transport)


def test_entity_path_without_site_uri_is_not_resolved(settings, registry, endpoint):
    """Without SITE_URI configured, unknown paths are simply 404 (no entity resolution)."""
    app = create_app(settings, registry, transport=endpoint.transport)
    with TestClient(app) as c:
        assert c.get("/nope").status_code == 404


def test_entity_path_redirects_to_entity_page_for_html(settings, registry, endpoint):
    """An HTML request for an existing entity IRI is redirected to the /entity page."""
    app = _app_with_site_uri(settings, registry, endpoint, "https://kg.example.org")
    with TestClient(app) as c:
        r = c.get("/entity/http://example.org/rembrandt", follow_redirects=False)
        assert r.status_code == 302
        assert r.headers["location"] == "/entity?uri=http%3A%2F%2Fexample.org%2Frembrandt"


def test_entity_path_without_viewer_prefix_is_resolved(settings, registry, endpoint):
    """A path that is the IRI itself ("/http://…") is resolved below the SITE_URI base."""
    app = _app_with_site_uri(settings, registry, endpoint, "https://kg.example.org")
    with TestClient(app) as c:
        r = c.get("/http://example.org/rembrandt", follow_redirects=False)
        assert r.status_code == 302
        assert r.headers["location"] == "/entity?uri=http%3A%2F%2Fexample.org%2Frembrandt"


def test_entity_path_serves_rdf_for_existing_entity(settings, registry, endpoint):
    """An RDF request for an existing entity IRI is serialized from its triples."""
    app = _app_with_site_uri(settings, registry, endpoint, "https://kg.example.org")
    with TestClient(app) as c:
        r = c.get("/entity/http://example.org/rembrandt", headers={"Accept": "text/turtle"})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/turtle")
        ask = [q for q in endpoint.requests if q["query"].lstrip().upper().startswith("ASK")]
        assert len(ask) == 1
        assert "<http://example.org/rembrandt>" in ask[0]["query"]
        # The serialization carries the triples of that entity.
        assert "@prefix schema:" in r.text


def test_entity_path_serves_json_ld_for_existing_entity(settings, registry, endpoint):
    app = _app_with_site_uri(settings, registry, endpoint, "https://kg.example.org")
    with TestClient(app) as c:
        r = c.get("/entity/http://example.org/rembrandt", headers={"Accept": "application/ld+json"})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/ld+json")


def test_entity_path_serves_rdf_xml_for_existing_entity(settings, registry, endpoint):
    app = _app_with_site_uri(settings, registry, endpoint, "https://kg.example.org")
    with TestClient(app) as c:
        r = c.get("/entity/http://example.org/rembrandt", headers={"Accept": "application/rdf+xml"})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/rdf+xml")


def test_entity_path_serves_n_triples_for_existing_entity(settings, registry, endpoint):
    app = _app_with_site_uri(settings, registry, endpoint, "https://kg.example.org")
    with TestClient(app) as c:
        r = c.get(
            "/entity/http://example.org/rembrandt", headers={"Accept": "application/n-triples"}
        )
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/n-triples")


def test_entity_path_unknown_entity_is_404(settings, registry, endpoint):
    """An entity IRI that does not exist in the default profile is still a 404."""
    app = _app_with_site_uri(settings, registry, endpoint, "https://kg.example.org")
    with TestClient(app) as c:
        assert c.get("/entity/http://example.org/unknown").status_code == 404
