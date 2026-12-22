"""A directory of Markdown and Jupyter Notebook files served as a documentation site.

URL mapping (``DOCS_PATH`` is the root directory):

* ``/``            -> ``index.md`` (or ``README.md``)
* ``/guide``       -> ``guide.md`` (or ``guide.ipynb``)
* ``/guide/``      -> ``guide/index.md`` (``/guide`` redirects here when there's no guide.md)
* ``/guide.md``    -> redirects to ``/guide``
* ``/guide.ipynb`` -> redirects to ``/guide``
* any other existing file (images, story assets, ...) is served as-is.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from .lodeon import extract_front_matter
from .markdown_render import _hidden, markdown_title
from .notebook_render import load_notebook, notebook_title

log = logging.getLogger("shmarql.docs")

INDEX_NAMES = ("index.md", "README.md", "readme.md")

# The front matter value of a documentation page that is viewable without a login.
PUBLIC_ACCESS = "public"


@dataclass
class Resolution:
    kind: str  # "markdown" | "notebook" | "file" | "redirect" | "missing"
    path: Path | None = None
    location: str = ""


@dataclass
class NavItem:
    title: str
    url: str
    children: list[NavItem] = field(default_factory=list)
    is_section: bool = False
    is_open: bool = False  # whether the branch is expanded in the navigation tree


class DocsSite:
    def __init__(self, root: Path):
        self.root = Path(root)
        self._title_cache: dict[Path, tuple[float, str, int | None]] = {}  # mtime, title, nav_order

    @property
    def exists(self) -> bool:
        return self.root.is_dir()

    def _safe(self, candidate: Path) -> Path | None:
        """Return the resolved path if it lies inside the docs root, else None."""
        try:
            resolved = candidate.resolve()
            resolved.relative_to(self.root.resolve())
        except (ValueError, OSError):
            return None
        return resolved

    def _index_of(self, directory: Path) -> Path | None:
        for name in INDEX_NAMES:
            candidate = directory / name
            if candidate.is_file():
                return candidate
        return None

    def resolve(self, url_path: str) -> Resolution:
        if not self.exists:
            return Resolution("missing")
        url_path = url_path.lstrip("/")
        if any(part.startswith(".") for part in url_path.split("/") if part):
            return Resolution("missing")
        target = self._safe(self.root / url_path) if url_path else self.root.resolve()
        if target is None:
            return Resolution("missing")

        if url_path == "" or url_path.endswith("/"):
            if target.is_dir():
                index = self._index_of(target)
                if index:
                    return Resolution("markdown", index)
            return Resolution("missing")

        if url_path.endswith(".md"):
            if target.is_file():
                clean = url_path[: -len(".md")]
                name = clean.rsplit("/", 1)[-1]
                if name in ("index", "README", "readme"):
                    clean = clean[: -len(name)]
                return Resolution("redirect", location="/" + clean)
            return Resolution("missing")

        if url_path.endswith(".ipynb"):
            if target.is_file():
                clean = url_path[: -len(".ipynb")]
                name = clean.rsplit("/", 1)[-1]
                if name in ("index", "README", "readme"):
                    clean = clean[: -len(name)]
                return Resolution("redirect", location="/" + clean)
            return Resolution("missing")

        md_file = self._safe(self.root / f"{url_path}.md")
        if md_file and md_file.is_file():
            return Resolution("markdown", md_file)
        nb_file = self._safe(self.root / f"{url_path}.ipynb")
        if nb_file and nb_file.is_file():
            return Resolution("notebook", nb_file)
        if target.is_dir():
            if self._index_of(target):
                return Resolution("redirect", location="/" + url_path + "/")
            return Resolution("missing")
        if target.is_file():
            return Resolution("file", target)
        return Resolution("missing")

    # -- access -----------------------------------------------------------------------
    def access_of(self, path: Path) -> str:
        """The ``access`` front matter of the documentation file at ``path``
        (``public`` or empty)."""
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return ""
        if path.suffix == ".ipynb":
            # A notebook carries its access front matter in a top-level "access" key
            # (or in its metadata).
            try:
                data = json.loads(text)
            except ValueError:
                return ""
            if not isinstance(data, dict):
                return ""
            access = data.get("access")
            if access is None and isinstance(data.get("metadata"), dict):
                access = data["metadata"].get("access")
            return str(access).strip().lower() if access is not None else ""
        meta, _body = extract_front_matter(text)
        access = meta.get("access")
        return str(access).strip().lower() if access is not None else ""

    def _owner_page(self, path: Path) -> Path | None:
        """The documentation page owning a docs file (the index of its directory), if any."""
        directory = path.parent
        root = self.root.resolve()
        while True:
            index = self._index_of(directory)
            if index is not None:
                return index
            if directory.resolve() == root:
                return None
            parent = directory.parent
            if parent == directory:
                return None
            directory = parent

    def is_public(self, url_path: str) -> bool:
        """Whether a documentation URL may be viewed without a login.

        Documentation pages (Markdown or Notebook) with ``access: public`` are public;
        every other page (and the media files of private pages) requires a login.
        """
        if not self.exists:
            return False
        resolution = self.resolve(url_path)
        if resolution.kind in ("markdown", "notebook"):
            return resolution.path is not None and self.access_of(resolution.path) == PUBLIC_ACCESS
        if resolution.kind == "redirect":
            return self.is_public(resolution.location)
        if resolution.kind == "file":
            owner = self._owner_page(resolution.path) if resolution.path is not None else None
            return owner is not None and self.access_of(owner) == PUBLIC_ACCESS
        return False

    # -- navigation -------------------------------------------------------------------
    def title_of(self, path: Path) -> str:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return path.stem
        cached = self._title_cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        fallback = path.stem if path.name not in INDEX_NAMES else path.parent.name or "Home"
        order = None
        try:
            if path.suffix == ".ipynb":
                nb = load_notebook(path)
                title = notebook_title(nb, fallback=fallback)
            else:
                meta, body = extract_front_matter(path.read_text(encoding="utf-8"))
                title = markdown_title(meta, body, fallback.replace("-", " ").replace("_", " "))
                order = meta.get("nav_order")
        except (OSError, UnicodeDecodeError, ValueError):
            title = fallback
        if not isinstance(order, int) or isinstance(order, bool):
            order = None  # only an integer nav_order counts
        self._title_cache[path] = (mtime, title, order)
        return title

    def _hidden_from_index(self, path: Path) -> bool:
        """Whether the ``hide`` front matter of the page at ``path`` names ``fromindex``.

        ``hide`` may be a single string, a list of strings, or a mapping with
        ``true``/``false`` values, mirroring Material for MkDocs.  A page hidden
        ``fromindex`` is still rendered and reachable, it just does not show up
        in the left-hand documentation navigation tree.
        """
        try:
            if path.suffix == ".ipynb":
                nb = load_notebook(path)
                hide = nb.get("hide")
                if hide is None and isinstance(nb.get("metadata"), dict):
                    hide = nb["metadata"].get("hide")
                meta = {"hide": hide} if hide is not None else {}
            else:
                meta, _body = extract_front_matter(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            return False
        return _hidden(meta, "fromindex")

    def _nav_key(self, entry: Path) -> tuple:
        """Entries with front matter ``nav_order`` (a folder: in its index) first, by that number."""
        page = self._index_of(entry) if entry.is_dir() else entry
        if page is not None and page.suffix == ".md":
            self.title_of(page)
            cached = self._title_cache.get(page)
            if cached and cached[2] is not None:
                return (0, cached[2], 0, entry.name.lower())
        return (1, 0, entry.is_dir(), entry.name.lower())

    def url_of(self, path: Path) -> str:
        rel = path.resolve().relative_to(self.root.resolve()).as_posix()
        if path.name in INDEX_NAMES:
            parent = rel[: -len(path.name)]
            return "/" + parent
        return "/" + rel[: -len(path.suffix)]

    def source_path_of(self, path: Path) -> str:
        """The documentation-relative path of a documentation file, e.g. ``guide/setup.md``."""
        try:
            return path.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return path.name

    def nav(self, current_url: str | None = None) -> list[NavItem]:
        """Return the documentation tree, optionally opening the path to ``current_url``."""
        if not self.exists:
            return []
        items = self._nav_dir(self.root)
        if current_url:
            self._open_path(items, current_url)
        return items

    def _open_path(self, items: list[NavItem], current_url: str) -> None:
        """Mark the tree nodes on the path to ``current_url`` (inclusive) as open."""
        for item in items:
            if self._is_on_path(item, current_url):
                item.is_open = True
                if item.children:
                    self._open_path(item.children, current_url)

    def _is_on_path(self, item: NavItem, current_url: str) -> bool:
        if not item.children:
            return item.url == current_url
        if not item.url:
            # A pure grouping without its own page: relevant when a child is.
            return any(self._is_on_path(child, current_url) for child in item.children)
        return self._url_covers(item.url, current_url)

    @staticmethod
    def _url_covers(url: str, current_url: str) -> bool:
        """Whether ``url`` is ``current_url`` itself or one of its ancestor directories."""
        if url == "/":
            return True
        prefix = url if url.endswith("/") else url + "/"
        return current_url == url or current_url.startswith(prefix)

    def _nav_dir(self, directory: Path) -> list[NavItem]:
        items: list[NavItem] = []
        try:
            entries = sorted(directory.iterdir(), key=self._nav_key)
        except OSError:
            return items
        for entry in entries:
            if entry.name.startswith((".", "_")):
                continue
            if entry.is_file() and entry.suffix in (".md", ".ipynb"):
                if entry.name in INDEX_NAMES and directory != self.root:
                    continue  # represented by the section itself
                if entry.name in INDEX_NAMES:
                    if self._hidden_from_index(entry):
                        continue
                    items.insert(0, NavItem(self.title_of(entry), "/"))
                    continue
                if self._hidden_from_index(entry):
                    continue
                items.append(NavItem(self.title_of(entry), self.url_of(entry)))
            elif entry.is_dir():
                index = self._index_of(entry)
                children = self._nav_dir(entry)
                if not index and not children:
                    continue
                if index is not None and self._hidden_from_index(index):
                    continue  # the section's own page is hidden from the index
                title = self.title_of(index) if index else entry.name.replace("-", " ")
                url = self.url_of(index) if index else ""
                items.append(NavItem(title, url, children, is_section=True))
        return items
