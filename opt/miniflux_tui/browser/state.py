from __future__ import annotations

from collections.abc import Mapping, Set
from dataclasses import dataclass, field, replace
from typing import Literal

from ..api.data import Category, Entry, Feed
from .keymap import Action

BATCH_SIZE = 10
_SCROLL_OFF = 3

type Source = Category | Feed | Literal["unread", "all", "history", "categories"]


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
    anchor: int | None = None
    message: str = "↔ …"


def fit(state: State, *, height: int, article_height: int | None = None) -> State:
    margin = min(_SCROLL_OFF, (height - 1) // 2)

    def fit_view(view: View) -> View:
        first = view.cursor - height + margin + 1
        last = min(view.cursor - margin, len(view.items) - (0 if view.more else height))
        return replace(view, offset=max(0, min(max(view.offset, first), last)))

    return replace(
        state,
        stack=tuple(map(fit_view, state.stack)),
        scroll_end=max(0, article_height - height) if article_height is not None else 0,
        scroll=(
            state.scroll
            if article_height is None
            else min(state.scroll, max(0, article_height - height))
        ),
    )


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


def _move(state: State, *, delta: int, page_size: int) -> State:
    if state.reading:
        return replace(state, scroll=max(0, state.scroll + delta))
    view = state.stack[-1]
    count = len(view.items) + (page_size if view.more else 0)
    view = replace(view, cursor=max(0, min(count - 1, view.cursor + delta)))
    return replace(
        state,
        stack=(*state.stack[:-1], view),
        scroll=0,
    )


def preview_view(state: State) -> View | None:
    if isinstance(folder := selected(state.stack[-1]), Folder):
        if state.preview is not None and state.preview.folder is folder:
            return state.preview
        return View(
            folder=folder, items=folder.children or (), more=folder.children is None
        )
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


def update(state: State, *, action: Action, page_size: int = 1) -> State:
    view = state.stack[-1]
    item = selected(view)
    match action:
        case Action.CANCEL:
            return replace(state, anchor=None)
        case Action.VISUAL if not state.reading:
            anchor = (
                view.cursor
                if state.anchor is None and isinstance(item, Entry)
                else None
            )
            return replace(state, anchor=anchor)
        case Action.TOGGLE_READ if state.anchor is not None:
            marked = selection(state)
            identifiers = {
                item.id
                for item in view.items[marked.start : marked.stop]
                if isinstance(item, Entry)
            }
            return replace(state, read=state.read ^ identifiers, anchor=None)
        case Action.BACK:
            ascend = not state.reading and len(state.stack) > 1
            return replace(
                state,
                preview=view if ascend else state.preview,
                reading=False,
                anchor=None,
                scroll=0,
                stack=state.stack[:-1] if ascend else state.stack,
            )
        case Action.TOGGLE_READING if state.reading:
            return replace(state, reading=False)
        case Action.OPEN | Action.TOGGLE_READING if not state.reading:
            if isinstance(item, Entry):
                return replace(
                    state, reading=True, anchor=None, read=state.read | {item.id}
                )
            child = preview_view(state)
            if child is not None and (child.items or child.folder.children is None):
                return replace(
                    state, scroll=0, anchor=None, stack=(*state.stack, child)
                )
        case Action.DOWN:
            return _move(state, delta=1, page_size=page_size)
        case Action.UP:
            return _move(state, delta=-1, page_size=page_size)
        case Action.PAGE_DOWN:
            return _move(state, delta=page_size, page_size=page_size)
        case Action.PAGE_UP:
            return _move(state, delta=-page_size, page_size=page_size)
        case Action.QUARTER_DOWN:
            return _move(state, delta=max(1, page_size // 4), page_size=page_size)
        case Action.QUARTER_UP:
            return _move(state, delta=-max(1, page_size // 4), page_size=page_size)
        case Action.TOP | Action.BOTTOM:
            if state.reading:
                return replace(
                    state, scroll=state.scroll_end if action == Action.BOTTOM else 0
                )
            cursor = max(0, len(view.items) - 1) if action == Action.BOTTOM else 0
            return set_view(state, view=replace(view, cursor=cursor))
        case Action.TOGGLE_READ if isinstance(item, Entry):
            return replace(state, read=state.read ^ {item.id})
        case Action.READ_NEXT if isinstance(item, Entry):
            state = replace(state, read=state.read | {item.id})
            if view.cursor + 1 < len(view.items):
                next_view = replace(view, cursor=view.cursor + 1)
                state = replace(state, stack=(*state.stack[:-1], next_view), scroll=0)
                if state.reading and isinstance(
                    next_item := selected(next_view), Entry
                ):
                    state = replace(state, read=state.read | {next_item.id})
                return state
            return replace(state, message="⊣")
    return state


def next_page(view: View, *, page_size: int) -> bool:
    return (
        view.more and not view.loading and view.cursor + 2 * page_size > len(view.items)
    )


def initialize(root: Folder) -> State:
    return State(stack=(View(folder=root, items=root.children or ()),), message="")


def set_message(state: State, *, message: str) -> State:
    return replace(state, message=message)


def set_read(state: State, *, statuses: Mapping[int, bool]) -> State:
    return replace(
        state,
        read=(state.read - statuses.keys())
        | {identifier for identifier, read in statuses.items() if read},
    )


def refresh_preview(state: State) -> State:
    return replace(state, preview=preview_view(state))


def cancel_loads(state: State, *, tokens: Set[object]) -> State:
    return replace(
        state,
        stack=tuple(
            replace(view, loading=False) if view.token in tokens else view
            for view in state.stack
        ),
    )


def start_load(state: State, *, view: View) -> State:
    return set_view(state, view=replace(view, loading=True))


def _view(state: State, *, token: object) -> View | None:
    return next(
        (
            view
            for view in (*state.stack, state.preview)
            if view is not None and view.token is token
        ),
        None,
    )


def fail_load(state: State, *, token: object, message: str) -> State:
    if (view := _view(state, token=token)) is not None:
        state = set_view(state, view=replace(view, more=False, loading=False))
    return set_message(state, message=message)


def append_page(
    state: State, *, items: tuple[Folder | Entry, ...], token: object
) -> State:
    view = _view(state, token=token)
    if view is None:
        return state
    entries = (*view.items, *items)
    more = len(items) == BATCH_SIZE
    view = replace(
        view,
        items=entries,
        cursor=view.cursor if more else min(view.cursor, max(0, len(entries) - 1)),
        more=more,
        loading=False,
    )
    return replace(set_view(state, view=view), message="")
