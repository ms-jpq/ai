from asyncio import Task
from collections.abc import Callable, Coroutine, Set
from dataclasses import replace
from typing import Any

from ..api import endpoints
from ..api.client import Client
from ..api.data import Category, Entry, Feed, Status
from .catalog import Folder, Item, folder
from .state import State, View, entry_statuses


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
        and view.cursor + page_size > len(view.items)
    )


def schedule(
    state: State,
    *,
    rows: int,
    loading: dict[object, Task[None]],
    load: Callable[[View], Coroutine[Any, Any, None]],
    spawn: Callable[[Coroutine[Any, Any, None]], Task[None]],
) -> None:
    current = state.stack[-1]
    visible = (current, state.preview) if state.preview is not None else (current,)
    for token in loading.keys() - {view.token for view in visible}:
        loading.pop(token).cancel()
    for token in [token for token, task in loading.items() if task.done()]:
        del loading[token]

    for view in (current,) if state.reading else visible:
        if view.token not in loading and next_page(view, page_size=rows):
            loading[view.token] = spawn(load(view))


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
    view = _view(state, token=token)
    return state.update(
        view=replace(view, more=False) if view else None, message=message
    )


def append_page(
    state: State,
    *,
    items: tuple[Item, ...],
    token: object,
    page_size: int,
    pending: Set[int] = frozenset(),
) -> State:
    view = _view(state, token=token)
    if view is None:
        return state
    return state.update(
        view=extend_view(view, items=items, page_size=page_size),
        statuses=entry_statuses(items, pending=pending),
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
    )
