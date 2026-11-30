from __future__ import annotations

from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass, field
from types import EllipsisType

from ..api.data import Entry
from ..ranger.tui import Rectangle
from .catalog import Folder, Item


@dataclass(frozen=True, slots=True)
class View:
    folder: Folder
    items: tuple[Item, ...]
    cursor: int = 0
    offset: int = 0
    more: bool = False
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

    def update(
        self,
        *,
        stack: tuple[View, ...] | None = None,
        view: View | None = None,
        preview: View | None | EllipsisType = ...,
        read: frozenset[int] | None = None,
        statuses: Mapping[int, bool] | None = None,
        reading: bool | None = None,
        scroll: int | None = None,
        scroll_end: int | None = None,
        article_rectangle: Rectangle | None | EllipsisType = ...,
        anchor: int | None | EllipsisType = ...,
        message: str | None = None,
    ) -> State:
        stack = self.stack if stack is None else stack
        preview = self.preview if preview is ... else preview
        if view is not None:
            stack = tuple(view if item.token is view.token else item for item in stack)
            if preview is not None and preview.token is view.token:
                preview = view
        read = self.read if read is None else read
        if statuses:
            read = (read - statuses.keys()) | {
                identifier for identifier, marked in statuses.items() if marked
            }
        return State(
            stack=stack,
            preview=preview,
            read=read,
            reading=self.reading if reading is None else reading,
            scroll=self.scroll if scroll is None else scroll,
            scroll_end=self.scroll_end if scroll_end is None else scroll_end,
            article_rectangle=(
                self.article_rectangle
                if article_rectangle is ...
                else article_rectangle
            ),
            anchor=self.anchor if anchor is ... else anchor,
            message=self.message if message is None else message,
        )


def selected(view: View) -> Item | None:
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


def preview_view(state: State, *, folder: Folder) -> View:
    if state.preview is not None and state.preview.folder is folder:
        return state.preview
    return View(
        folder=folder, items=folder.children or (), more=folder.children is None
    )


def initialize(root: Folder) -> State:
    return State(stack=(View(folder=root, items=root.children or ()),), message="")


def entry_statuses(items: Iterable[Item], *, pending: Set[int]) -> dict[int, bool]:
    return {
        item.id: item.status == "read"
        for item in items
        if isinstance(item, Entry) and item.id not in pending
    }


def refresh_preview(state: State) -> State:
    item = selected(state.stack[-1])
    return state.update(
        preview=preview_view(state, folder=item) if isinstance(item, Folder) else None,
    )
