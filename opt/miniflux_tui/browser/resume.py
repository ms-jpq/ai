from collections.abc import AsyncIterator
from dataclasses import replace
from http import HTTPStatus
from urllib.error import HTTPError

from ..api import endpoints
from ..api.client import Client
from ..api.data import Category, Entry, Feed
from . import nav
from .bookmark import Bookmark
from .state import (
    BATCH_SIZE,
    Folder,
    Source,
    State,
    View,
    initialize,
    selected,
    set_read,
)

type Pages = dict[object, AsyncIterator[tuple[Folder | Entry, ...]]]


def _key(value: Folder | Entry | Source | int | None) -> tuple[str, int] | str | None:
    match value:
        case Folder(source=source):
            return _key(source)
        case Category(id=identifier):
            return "category", identifier
        case Feed(id=identifier):
            return "feed", identifier
        case Entry(id=identifier) | int(identifier):
            return "entry", identifier
        case _:
            return value


async def restore(saved: Bookmark, *, connection: Client) -> tuple[State, Pages]:
    state = initialize(nav.catalog())
    pages: Pages = {}
    found = False
    for location in saved.locations:
        view = state.stack[-1]
        if _key(view.folder) != _key(location.source):
            found = False
            break
        target = _key(location.target)
        if view.folder.children is None:
            stream = nav.fetch(view.folder, connection=connection)
            pages[view.token] = stream
            while True:
                batch: tuple[Folder | Entry, ...] = await anext(stream, ())
                view = replace(
                    view, items=(*view.items, *batch), more=len(batch) == BATCH_SIZE
                )
                if (
                    (target is None and len(view.items) > location.cursor)
                    or any(_key(item) == target for item in view.items)
                    or not view.more
                ):
                    break
                *_, last_item = batch
                match last_item, location.target:
                    case Entry(id=last), int(identifier) if last < identifier:
                        break

        if isinstance(location.target, int) and not any(
            _key(item) == target for item in view.items
        ):
            try:
                entry = await endpoints.entry(connection, entry_id=location.target)
            except HTTPError as error:
                if error.code != HTTPStatus.NOT_FOUND:
                    raise
            else:
                entries = tuple(item for item in view.items if isinstance(item, Entry))
                ordered = sorted(
                    (*entries, entry), key=lambda item: item.id, reverse=True
                )
                view = replace(
                    view,
                    items=tuple(ordered),
                )

        cursor = next(
            (index for index, item in enumerate(view.items) if _key(item) == target),
            None,
        )
        found = cursor is not None or target is None
        view = replace(
            view,
            cursor=(
                min(location.cursor, max(0, len(view.items) - 1))
                if cursor is None
                else cursor
            ),
            offset=location.offset,
        )
        state = replace(state, stack=(*state.stack[:-1], view))
        state = set_read(
            state,
            statuses={
                item.id: item.status == "read"
                for item in view.items
                if isinstance(item, Entry)
            },
        )
        if not found:
            break
        if len(state.stack) < len(saved.locations):
            match selected(view):
                case Folder() as folder:
                    state = replace(
                        state,
                        stack=(
                            *state.stack,
                            View(folder=folder, items=folder.children or ()),
                        ),
                    )
                case _:
                    found = False
                    break

    restored = found and len(state.stack) == len(saved.locations)
    return (
        replace(
            state,
            reading=restored
            and saved.reading
            and isinstance(selected(state.stack[-1]), Entry),
            scroll=saved.scroll if restored else 0,
            message="" if restored else "↩ Saved item unavailable",
        ),
        pages,
    )
