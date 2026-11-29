from asyncio import Task
from collections.abc import Callable, Coroutine, Set
from dataclasses import replace
from typing import Any

from ..api import endpoints
from ..api.client import Client
from ..api.data import Category, Entry, Feed, Status
from .catalog import Folder, Item, folder
from .state import State, View, set_view


async def fetch(view: View, *, connection: Client, page_size: int) -> tuple[Item, ...]:
    resource = "/v1/entries"
    statuses: tuple[Status, ...] = ("unread",)
    match view.folder.source:
        case "categories":
            return tuple(map(folder, await endpoints.categories(connection)))
        case Category(id=category_id):
            return tuple(
                map(folder, await endpoints.feeds(connection, category_id=category_id))
            )
        case Feed(id=feed_id):
            resource = f"/v1/feeds/{feed_id}/entries"
        case "all":
            statuses = ("unread", "read")
        case "history":
            statuses = ("read",)
        case None:
            assert False, view.folder
    last = view.items[-1] if view.items else None
    return await endpoints.entry_page(
        connection,
        resource=resource,
        statuses=statuses,
        limit=page_size,
        before_entry_id=last.id if isinstance(last, Entry) else None,
    )


def next_page(view: View, *, page_size: int) -> bool:
    return (
        view.folder.source is not None
        and view.more
        and not view.loading
        and view.cursor + page_size > len(view.items)
    )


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


def schedule(
    state: State,
    *,
    rows: int,
    loading: dict[object, Task[None]],
    load: Callable[[View], Coroutine[Any, Any, None]],
    spawn: Callable[[Coroutine[Any, Any, None]], Task[None]],
) -> State:
    current = state.stack[-1]
    visible = (current, state.preview) if state.preview is not None else (current,)
    if hidden := loading.keys() - {view.token for view in visible}:
        for token in hidden:
            loading.pop(token).cancel()
        state = cancel_loads(state, tokens=hidden)

    for view in (current,) if state.reading else visible:
        if next_page(view, page_size=rows):
            state = start_load(state, view=view)
            loading[view.token] = spawn(load(view))
    return state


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
    return replace(state, message=message)


def append_page(
    state: State, *, items: tuple[Item, ...], token: object, page_size: int
) -> State:
    view = _view(state, token=token)
    if view is None:
        return state
    return replace(
        set_view(state, view=extend_view(view, items=items, page_size=page_size)),
        message="",
    )


def extend_view(view: View, *, items: tuple[Item, ...], page_size: int) -> View:
    entries = (*view.items, *items)
    more = len(items) == page_size and isinstance(items[-1], Entry)
    return replace(
        view,
        items=entries,
        cursor=view.cursor if more else min(view.cursor, max(0, len(entries) - 1)),
        more=more,
        loading=False,
    )
