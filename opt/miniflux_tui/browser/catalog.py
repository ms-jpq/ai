from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..api.data import Category, Entry, Feed

type _CatalogSource = Literal["unread", "all", "history", "categories"]
type Source = Category | Feed | _CatalogSource
type Item = Folder | Entry

_LEGENDS: dict[_CatalogSource, str] = {
    "all": "∀",
    "unread": "●",
    "history": "○",
    "categories": "≡",
}


@dataclass(frozen=True, slots=True)
class Folder:
    title: str
    children: tuple[Item, ...] | None
    source: Source | None = None


def folder(source: Source) -> Folder:
    title = _LEGENDS[source] if isinstance(source, str) else source.title
    return Folder(title=title, children=None, source=source)


def root() -> Folder:
    return Folder(title="~", children=tuple(map(folder, _LEGENDS)))
