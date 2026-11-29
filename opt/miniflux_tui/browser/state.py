from __future__ import annotations

from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass, field, replace
from typing import Literal

from ..api.data import Category, Entry, Feed
from ..ranger.tui import Rectangle

type CatalogSource = Literal["unread", "all", "history", "categories"]
type Source = Category | Feed | CatalogSource


@dataclass(frozen=True, slots=True)
class Folder:
    title: str
    children: tuple[Folder | Entry, ...] | None
    source: Source | None = None


@dataclass(frozen=True, slots=True)
class View:
    folder: Folder
    items: tuple[Folder | Entry, ...]
    cursor: int = 0
    offset: int = 0
    more: bool = False
    loading: bool = False
    token: object = field(default_factory=object, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class State:
    stack: tuple[View, ...] = (
        View(
            folder=Folder(title="Miniflux", children=()),
            items=(),
        ),
    )
    preview: View | None = None
    read: frozenset[int] = frozenset()
    reading: bool = False
    scroll: int = 0
    scroll_end: int = 0
    article_rectangle: Rectangle | None = None
    anchor: int | None = None
    message: str = "↔ …"


def selected(view: View) -> Folder | Entry | None:
    return view.items[view.cursor] if view.cursor < len(view.items) else None


def unread(state: State) -> int:
    return sum(
        isinstance(item, Entry) and item.id not in state.read
        for item in state.stack[-1].items
    )


def selection(state: State) -> range:
    if state.anchor is None:
        return range(0)
    first, last = sorted((state.anchor, state.stack[-1].cursor))
    return range(first, last + 1)


def preview_view(state: State) -> View | None:
    match selected(state.stack[-1]), state.preview:
        case Folder() as folder, View() as preview if preview.folder is folder:
            return preview
        case Folder(children=children) as folder, _:
            return View(folder=folder, items=children or (), more=children is None)
        case _:
            return None


def set_view(state: State, *, view: View) -> State:
    return replace(
        state,
        stack=tuple(view if item.token is view.token else item for item in state.stack),
        preview=(
            view
            if state.preview is not None and state.preview.token is view.token
            else state.preview
        ),
    )


def initialize(root: Folder) -> State:
    return State(stack=(View(folder=root, items=root.children or ()),), message="")


def set_read(state: State, *, statuses: Mapping[int, bool]) -> State:
    return replace(
        state,
        read=(state.read - statuses.keys())
        | {identifier for identifier, read in statuses.items() if read},
    )


def apply_entry_statuses(
    state: State, items: Iterable[Folder | Entry], *, pending: Set[int] = frozenset()
) -> State:
    return set_read(
        state,
        statuses={
            item.id: item.status == "read"
            for item in items
            if isinstance(item, Entry) and item.id not in pending
        },
    )


def refresh_preview(state: State) -> State:
    return replace(state, preview=preview_view(state))
