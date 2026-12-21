import shutil

from fastapi.testclient import TestClient

from shmarql.main import create_app
from shmarql.markdown_render import MarkdownRenderer
from shmarql.shortcodes import ShortcodeRegistry, parse_args

from conftest import FIXTURES


def test_unknown_shortcode_is_left_as_is():
    page = MarkdownRenderer().render("{{% nope x %}}\n")
    assert "{{% nope x %}}" in page.html


def test_self_closing_shortcode_calls_callable():
    registry = ShortcodeRegistry({"fig": "shmarql.shortcodes:fig"})
    page = MarkdownRenderer(shortcodes=registry).render("{{% fig assets/pic.png %}}\n")
    assert '<img alt="" src="assets/pic.png" />' in page.html


def test_named_and_positional_args():
    def badge(text, color="blue", **kwargs):
        return f'<span style="color:{color}">{text}</span>'

    registry = ShortcodeRegistry({"badge": badge})
    page = MarkdownRenderer(shortcodes=registry).render(
        '{{% badge "hi" color="red" %}}\n'
    )
    assert '<span style="color:red">hi</span>' in page.html


def test_paired_shortcode_passes_inner_content():
    def wrap(content="", **kwargs):
        return f"<b>{content}</b>"

    registry = ShortcodeRegistry({"b": wrap})
    page = MarkdownRenderer(shortcodes=registry).render("{{% b %}}bold{{% /b %}}\n")
    assert "<b>bold</b>" in page.html


def test_html_delimiters_shortcode():
    def em(content="", **kwargs):
        return f"<em>{content}</em>"

    registry = ShortcodeRegistry({"em": em})
    page = MarkdownRenderer(shortcodes=registry).render("{{< em >}}hi{{< /em >}}\n")
    assert "<em>hi</em>" in page.html


def test_parse_args():
    args = parse_args('src="a.png" alt="a pic" flag=true "positional"')
    assert args.named == {"src": "a.png", "alt": "a pic", "flag": "true"}
    assert args.positional == ["positional"]


def test_parse_args_notation_bareword():
    # Iconclass notations contain parentheses and plus signs.
    args = parse_args('54A81(+5) lang="de"')
    assert args.positional == ["54A81(+5)"]
    assert args.named == {"lang": "de"}


def test_notation_arg_reaches_callable():
    def notation(text, **kwargs):
        return text

    registry = ShortcodeRegistry({"ic": notation})
    page = MarkdownRenderer(shortcodes=registry).render("{{% ic 54A81(+5) %}}\n")
    assert "54A81(+5)" in page.html


def test_from_yaml_resolves_import_strings(tmp_path):
    path = tmp_path / "shortcodes.yaml"
    path.write_text("fig: shmarql.shortcodes:fig\n", encoding="utf-8")
    registry = ShortcodeRegistry.from_yaml(path)
    assert "fig" in registry.callables
    assert registry.render("{{% fig assets/pic.png %}}\n") == "![](assets/pic.png)\n"


def test_from_yaml_missing_file_gives_empty_registry(tmp_path):
    registry = ShortcodeRegistry.from_yaml(tmp_path / "does-not-exist.yaml")
    assert registry.callables == {}


def test_page_renders_configured_shortcode(settings, registry, endpoint, tmp_path):
    """A docs page with ``{{% fig ... %}}`` is expanded by the configured callable."""
    docs = tmp_path / "docs"
    shutil.copytree(FIXTURES / "docs", docs)
    (docs / "pic.md").write_text(
        "---\ntitle: Pic\n---\n{{% fig assets/pic.png %}}\n", encoding="utf-8"
    )
    shortcodes = tmp_path / "shortcodes.yaml"
    shortcodes.write_text("fig: shmarql.shortcodes:fig\n", encoding="utf-8")
    settings.docs_path = docs
    settings.shortcodes_path = shortcodes
    app = create_app(settings=settings, registry=registry, transport=endpoint.transport)
    with TestClient(app) as c:
        r = c.get("/pic")
        assert r.status_code == 200
        assert '<img alt="" src="assets/pic.png" />' in r.text
