"""Render Jupyter Notebook (``.ipynb``) files as HTML pages.

Notebooks are documentation pages like Markdown ones: they are resolved at the clean
URL (without the ``.ipynb`` extension), listed in the navigation, and rendered to
HTML. Each cell becomes part of the page: markdown cells go through the shared
:class:`~shmarql.markdown_render.MarkdownRenderer` (so fences, admonitions, code
highlighting and link rewriting behave as on Markdown pages), code cells are
highlighted with Pygments, and outputs are shown next to the input.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from pathlib import Path
from typing import Any

from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name, guess_lexer

from .markdown_render import MarkdownRenderer, RenderedPage

_HEADING_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)


def load_notebook(path: Path) -> dict[str, Any]:
    """Load an ``.ipynb`` file as a dict; raise ``ValueError`` when it is not JSON."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def notebook_title(nb: dict[str, Any], fallback: str = "") -> str:
    """The notebook title: the ``title`` or ``name`` metadata, else the first heading of a
    markdown cell, else ``fallback``."""
    meta = nb.get("metadata")
    if isinstance(meta, dict):
        for key in ("title", "name"):
            value = meta.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    for cell in nb.get("cells") or []:
        if isinstance(cell, dict) and cell.get("cell_type") == "markdown":
            match = _HEADING_RE.search(cell_source(cell))
            if match:
                return match.group(1).strip()
    return fallback


def cell_source(cell: dict[str, Any]) -> str:
    """The source of a notebook cell as a single string."""
    source = cell.get("source", "")
    if isinstance(source, str):
        return source
    if isinstance(source, list):
        return "".join(str(line) for line in source)
    return ""


def _cell_language(cell: dict[str, Any]) -> str | None:
    meta = cell.get("metadata")
    if isinstance(meta, dict):
        value = meta.get("language")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _kernel_language(nb: dict[str, Any]) -> str | None:
    meta = nb.get("metadata")
    if not isinstance(meta, dict):
        return None
    kernelspec = meta.get("kernelspec")
    if isinstance(kernelspec, dict) and isinstance(kernelspec.get("language"), str):
        return kernelspec["language"]
    return None


def _lexer_for(code: str, language: str | None) -> Any:
    """The Pygments lexer for a code cell's source: by language name, else guessed."""
    if language:
        try:
            return get_lexer_by_name(language)
        except Exception:  # noqa: BLE001 - unknown language name
            pass
    if not code.strip():
        return None
    try:
        return guess_lexer(code)
    except Exception:  # noqa: BLE001 - no lexer could be guessed
        return None


def _code_block_html(code: str, language: str | None) -> str:
    """HTML for a code block: Pygments syntax highlighting when a lexer is found."""
    lexer = _lexer_for(code, language)
    if lexer is None:
        escaped = html_lib.escape(code)
        return (
            '<div class="language-text highlight">'
            f"<pre><span></span><code>{escaped}</code></pre></div>"
        )
    formatter = HtmlFormatter(cssclass=f"language-{language or 'text'} highlight")
    return highlight(code, lexer, formatter)


def render_output(out: dict[str, Any]) -> str:
    """HTML for one notebook output: stream text, display data (text or images)."""
    output_type = out.get("output_type")
    if output_type == "stream":
        text = out.get("text") or []
        if isinstance(text, list):
            text = "".join(str(line) for line in text)
        return f"<pre>{html_lib.escape(str(text))}</pre>"
    data = out.get("data") or {}
    parts: list[str] = []
    for mime, value in data.items():
        if mime == "text/plain":
            if isinstance(value, list):
                value = "".join(str(line) for line in value)
            if isinstance(value, str):
                parts.append(f"<pre>{html_lib.escape(value)}</pre>")
        elif isinstance(value, str) and mime.startswith("image/"):
            parts.append(f'<img src="data:{mime};base64,{value}" alt="">')
    return "\n".join(parts)


def render_code_cell(cell: dict[str, Any], nb: dict[str, Any]) -> str:
    """HTML for a code cell: the input code block, then its outputs (if any)."""
    code = cell_source(cell)
    language = _cell_language(cell) or _kernel_language(nb) or "python"
    parts = ['<div class="notebook-cell notebook-cell-code">', '<div class="notebook-cell-input">']
    # The highlighted block may end with a newline; strip it so the joined lines stay clean.
    parts.append(_code_block_html(code, language).rstrip("\n"))
    parts.append("</div>")
    outputs = cell.get("outputs")
    if isinstance(outputs, list) and outputs:
        parts.append('<div class="notebook-cell-output">')
        for out in outputs:
            if isinstance(out, dict) and out.get("output_type"):
                parts.append(render_output(out))
        parts.append("</div>")
    parts.append("</div>")
    return "\n".join(parts)


def render_cell(
    cell: dict[str, Any],
    index: int,
    markdown: MarkdownRenderer,
    nb: dict[str, Any],
    toc: list[Any],
) -> str:
    """HTML for one notebook cell; the table-of-contents tokens of its markdown
    content are appended to ``toc``."""
    cell_type = cell.get("cell_type", "code")
    if cell_type == "markdown":
        page = markdown.render(cell_source(cell), fallback_title=f"Cell {index + 1}")
        toc.extend(page.toc)
        return (
            '<div class="notebook-cell notebook-cell-markdown">\n'
            f'<div class="notebook-cell-content">{page.html}</div>\n'
            "</div>"
        )
    if cell_type == "code":
        return render_code_cell(cell, nb)
    # raw cell
    return (
        '<div class="notebook-cell notebook-cell-raw">'
        f"<pre><code>{html_lib.escape(cell_source(cell))}</code></pre>"
        "</div>"
    )


def render_notebook_html(nb: dict[str, Any], markdown: MarkdownRenderer) -> tuple[str, list[Any]]:
    """The HTML of a notebook's cells, and the table-of-contents tokens of its
    markdown cells."""
    blocks: list[str] = []
    toc: list[Any] = []
    cells = nb.get("cells")
    if isinstance(cells, list):
        for index, cell in enumerate(cells):
            if isinstance(cell, dict):
                blocks.append(render_cell(cell, index, markdown, nb, toc))
    return "\n".join(blocks), toc


class NotebookRenderer:
    """Renders .ipynb files as documentation pages (a :class:`RenderedPage`)."""

    def __init__(self, markdown: MarkdownRenderer | None = None):
        self.markdown = markdown

    def render(self, path: Path) -> RenderedPage:
        """Render the notebook at ``path`` into a :class:`RenderedPage`."""
        nb = load_notebook(path)
        markdown = self.markdown if self.markdown is not None else MarkdownRenderer()
        html, toc = render_notebook_html(nb, markdown)
        meta = {}
        if isinstance(nb, dict):
            # A notebook carries its ``hide`` front matter in a top-level key,
            # like the ``access`` key (or in its metadata).
            hide = nb.get("hide")
            if hide is None and isinstance(nb.get("metadata"), dict):
                hide = nb["metadata"].get("hide")
            if hide is not None:
                meta["hide"] = hide
        return RenderedPage(
            html=html,
            title=notebook_title(nb, fallback=path.stem),
            meta=meta,
            toc=toc,
            is_datastory=False,
            head="",
        )
