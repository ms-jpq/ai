from dataclasses import replace
from http import HTTPStatus
from urllib.error import HTTPError

from ..api import endpoints
from ..api.client import Client
from ..api.data import Entry
from . import nav, paging
from .bookmark import Bookmark, item_key
from .state import (
    Folder,
    State,
    View,
    apply_entry_statuses,
    initialize,
    selected,
)


async def restore(saved: Bookmark, *, connection: Client) -> tuple[State, paging.Pages]:
    state = initialize(nav.catalog())
    pages: paging.Pages = {}
    found = False
    for location in saved.locations:
        view = state.stack[-1]
        target = location.target
        entry_id = (
            int(target.removeprefix("entry/")) if target.startswith("entry/") else None
        )
        if view.folder.children is None:
            while True:
                batch = await paging.read_page(view, pages=pages, connection=connection)
                view = paging.extend_view(view, items=batch)
                if (
                    (not target and len(view.items) > location.cursor)
                    or any(item_key(item) == target for item in batch)
                    or not view.more
                ):
                    break
                match batch[-1], entry_id:
                    case Entry(id=last), int(identifier) if last < identifier:
                        break

        cursor = next(
            (
                index
                for index, item in enumerate(view.items)
                if item_key(item) == target
            ),
            None,
        )
        if cursor is None and entry_id is not None:
            try:
                entry = await endpoints.entry(connection, entry_id=entry_id)
            except HTTPError as error:
                if error.code != HTTPStatus.NOT_FOUND:
                    raise
            else:
                entries = [item for item in view.items if isinstance(item, Entry)]
                entries.append(entry)
                entries.sort(key=lambda item: item.id, reverse=True)
                view = replace(view, items=tuple(entries))
                if entry.id == entry_id:
                    cursor = entries.index(entry)
        found = cursor is not None or not target
        view = replace(
            view,
            cursor=(
                max(0, min(location.cursor, len(view.items) - 1))
                if cursor is None
                else cursor
            ),
            offset=location.offset,
        )
        state = replace(state, stack=(*state.stack[:-1], view))
        state = apply_entry_statuses(state, view.items)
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
