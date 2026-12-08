"""Unit tests for the Jupyter Notebook (.ipynb) rendering."""

import json
from pathlib import Path

from shmarql.markdown_render import MarkdownRenderer
from shmarql.notebook_render import NotebookRenderer, load_notebook, notebook_title

NOTEBOOK = {
    "cells": [
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": ["# A Title\n", "\n", "Some *text*.\n"],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {"language": "python"},
            "outputs": [{"output_type": "stream", "name": "stdout", "text": ["done\n"]}],
            "source": ["print('hi')\n"],
        },
    ],
    "metadata": {"name": "My Notebook", "kernelspec": {"language": "python", "name": "python3"}},
    "nbformat": 4,
    "nbformat_minor": 5,
}


def _write(tmp_path: Path, nb: dict) -> Path:
    path = tmp_path / "nb.ipynb"
    path.write_text(json.dumps(nb), encoding="utf-8")
    return path


def test_load_notebook(tmp_path: Path):
    nb = load_notebook(_write(tmp_path, NOTEBOOK))
    assert nb["metadata"]["name"] == "My Notebook"


def test_notebook_title_from_metadata():
    assert notebook_title(NOTEBOOK) == "My Notebook"


def test_notebook_title_falls_back_to_first_markdown_heading():
    nb = {"cells": [{"cell_type": "markdown", "metadata": {}, "source": ["# Fallback\n"]}]}
    assert notebook_title(nb, fallback="file") == "Fallback"


def test_notebook_title_fallback():
    assert notebook_title({}, fallback="file") == "file"


def test_notebook_renderer_renders_cells(tmp_path: Path):
    page = NotebookRenderer(MarkdownRenderer()).render(_write(tmp_path, NOTEBOOK))
    assert page.title == "My Notebook"
    assert "<h1" in page.html
    assert "Some <em>text</em>" in page.html
    assert "print" in page.html
    assert "done" in page.html
    assert '<div class="notebook-cell' in page.html
