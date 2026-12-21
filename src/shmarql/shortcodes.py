"""Shortcode engine: expand Hugo-style ``{{% name args %}}`` / ``{{< name args >}}``
shortcodes in documentation markdown by calling configured Python callables.

A configuration YAML file maps shortcode names to callables, referenced by an
import string (``module:attr`` or ``module.attr``):

.. code-block:: yaml

    # shortcodes.yaml
    fig: shmarql.shortcodes:fig   # a built-in
    badge: mypackage.shortcodes:badge   # a user-provided function

Each callable is invoked as ``func(*positional, **named)`` with the positional and
``key=value`` arguments written inside the shortcode; a paired shortcode also
receives its inner content as the ``content`` keyword argument. The returned
string is inserted into the Markdown source, so it can be plain Markdown or raw
HTML and is rendered like any other content.
"""

from __future__ import annotations

import importlib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger("shmarql.shortcodes")

# A callable returns the Markdown/HTML to insert in place of the shortcode.
ShortcodeCallable = Callable[..., str]

# Opening shortcode tag: {{% name args %}} or {{< name args >}}.
_OPEN_RE = re.compile(
    r"\{\{(?P<delim>%|<)\s*(?P<name>[\w\-]+)\s*(?P<args>.*?)\s*(?P<close>%|>)\}\}",
    re.DOTALL,
)
# Closing tag for a paired shortcode: {{% /name %}} or {{< /name >}}.
_CLOSE_RE = re.compile(
    r"\{\{(?P<delim>%|<)\s*/(?P<name>[\w\-]+)\s*(?P<close>%|>)\}\}", re.DOTALL
)

# One argument token: ``key="value"`` / ``key=value`` (named) or ``"quoted"`` / bareword (positional).
# Barewords may carry Iconclass notations like ``54A81(+5)``, so besides word
# characters they allow ``+``, ``(`` and ``)``.
_BAREWORD = r"[\w\-./:+()]"

_ARG_RE = re.compile(
    rf"([\w\-]+)\s*=\s*(?:\"([^\"]*)\"|({_BAREWORD}+))|\"([^\"]*)\"|({_BAREWORD}+)"
)


@dataclass
class ShortcodeArgs:
    positional: list[str]
    named: dict[str, str]


def parse_args(text: str) -> ShortcodeArgs:
    positional: list[str] = []
    named: dict[str, str] = {}
    for m in _ARG_RE.finditer(text):
        if m.group(1):
            named[m.group(1)] = m.group(2) if m.group(2) is not None else m.group(3)
        elif m.group(4) is not None:
            positional.append(m.group(4))
        elif m.group(5) is not None:
            positional.append(m.group(5))
    return ShortcodeArgs(positional, named)


def import_string(ref: str) -> Any:
    """Resolve an import string like ``module:attr`` or ``module.attr`` to an object."""
    if ":" in ref:
        module, _, attr = ref.partition(":")
    else:
        module, _, attr = ref.rpartition(".")
    return getattr(importlib.import_module(module), attr)


def _expand(text: str, callables: dict[str, ShortcodeCallable]) -> str:
    """Replace shortcode occurrences in ``text`` with the output of their callables."""
    parts: list[str] = []
    pos = 0
    while True:
        opening = _OPEN_RE.search(text, pos)
        if opening is None:
            parts.append(text[pos:])
            break
        parts.append(text[pos : opening.start()])
        delim = opening.group("delim")  # "%" (markdown) or "<" (HTML)
        name = opening.group("name")
        close_delim = ">" if delim == "<" else "%"
        content: str | None = None
        end = opening.end()
        closing = _CLOSE_RE.search(text, end)
        if (
            closing is not None
            and closing.group("delim") == delim
            and closing.group("name") == name
            and closing.group("close") == close_delim
        ):
            content = text[end : closing.start()]
            end = closing.end()
            if content:
                content = _expand(content, callables)
        callable_ = callables.get(name)
        if callable_ is None:
            # An unregistered shortcode is left as-is.
            parts.append(text[opening.start() : end])
        else:
            args = parse_args(opening.group("args"))
            kwargs = dict(args.named)
            if content is not None:
                kwargs["content"] = content
            try:
                output = callable_(*args.positional, **kwargs)
            except Exception as exc:  # noqa: BLE001 - a failing shortcode must not break the page
                log.warning("shortcode %r failed: %s", name, exc)
                output = f"<!-- shortcode {name} failed: {exc} -->"
            parts.append(output or "")
        pos = end
    return "".join(parts)


class ShortcodeRegistry:
    """Maps shortcode names to callables and expands them in Markdown text."""

    def __init__(self, callables: dict[str, ShortcodeCallable] | None = None) -> None:
        self.callables: dict[str, ShortcodeCallable] = {}
        if callables:
            for name, ref in callables.items():
                self.register(str(name), ref)

    @classmethod
    def from_yaml(cls, path: Path) -> ShortcodeRegistry:
        """Build a registry from a YAML file mapping names to callable import strings."""
        registry = cls()
        if not path.is_file():
            return registry
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ValueError(
                f"{path}: expected a mapping of shortcode names to callables"
            )
        for name, ref in data.items():
            registry.register(str(name), ref)
        return registry

    def register(self, name: str, ref: Any) -> None:
        """Register ``name`` to a callable given by an import string or a function."""
        if isinstance(ref, str):
            callable_ = import_string(ref)
        elif callable(ref):
            callable_ = ref
        else:
            raise TypeError(f"shortcode {name!r}: {ref!r} is not a callable or import string")
        self.callables[name] = callable_

    def render(self, text: str) -> str:
        """Expand the shortcodes in ``text``; text with no registered shortcodes is unchanged."""
        if not self.callables:
            return text
        return _expand(text, self.callables)


# -- Built-in shortcodes (reference them from shortcodes.yaml by import string) ----
def fig(src: str, alt: str = "", caption: str = "") -> str:
    """Render an image. ``src`` is the image URL/asset path; ``alt`` and ``caption``
    are optional. Returns a Markdown image, or an HTML figure when a caption is given."""
    if caption:
        from html import escape

        return (
            "<figure>\n"
            f"<img src=\"{escape(src)}\" alt=\"{escape(alt)}\">\n"
            f"<figcaption>{escape(caption)}</figcaption>\n"
            "</figure>"
        )
    return f"![{alt}]({src})"
