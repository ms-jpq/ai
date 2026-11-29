from collections.abc import AsyncIterator, Set
from dataclasses import replace

from ..api import endpoints
from ..api.client import Client
from ..api.data import Category, Entry, Feed, Status
from .nav import folder
from .state import Folder, State, View, set_view

BATCH_SIZE = 10

type Pages = dict[object, AsyncIterator[tuple[Folder | Entry, ...]]]


async def fetch(
    node: Folder, *, connection: Client
) -> AsyncIterator[tuple[Folder | Entry, ...]]:
    resource = "/v1/entries"
    statuses: tuple[Status, ...] = ("unread",)
    match node.source:
        case "categories":
            yield tuple(map(folder, await endpoints.categories(connection)))
            return
        case Category(id=category_id):
            yield tuple(
                map(folder, await endpoints.feeds(connection, category_id=category_id))
            )
            return
        case Feed(id=feed_id):
            resource = f"/v1/feeds/{feed_id}/entries"
        case "all":
            statuses = ("unread", "read")
        case "history":
            statuses = ("read",)
        case None:
            raise AssertionError("Cannot fetch a folder without a source")
    async for items in endpoints.entries(
        connection, resource=resource, statuses=statuses, limit=BATCH_SIZE
    ):
        yield items


def next_page(view: View, *, page_size: int) -> bool:
    return (
        view.more and not view.loading and view.cursor + 2 * page_size > len(view.items)
    )


async def read_page(
    view: View, *, pages: Pages, connection: Client
) -> tuple[Folder | Entry, ...]:
    if view.token not in pages:
        pages[view.token] = fetch(view.folder, connection=connection)
    return await anext(pages[view.token], ())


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
    return replace(state, message=message)


def append_page(
    state: State, *, items: tuple[Folder | Entry, ...], token: object
) -> State:
    view = _view(state, token=token)
    if view is None:
        return state
    return replace(set_view(state, view=extend_view(view, items=items)), message="")


def extend_view(view: View, *, items: tuple[Folder | Entry, ...]) -> View:
    entries = (*view.items, *items)
    more = len(items) == BATCH_SIZE
    return replace(
        view,
        items=entries,
        cursor=view.cursor if more else min(view.cursor, max(0, len(entries) - 1)),
        more=more,
        loading=False,
    )
