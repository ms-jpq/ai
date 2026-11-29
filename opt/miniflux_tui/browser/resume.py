from dataclasses import replace
from http import HTTPStatus
from urllib.error import HTTPError

from ..api import endpoints
from ..api.client import Client
from ..api.data import Entry
from . import catalog, paging
from .bookmark import Bookmark, Location, item_key
from .state import (
    State,
    View,
    apply_entry_statuses,
    initialize,
    preview_view,
    selected,
)


async def _locate(
    view: View, *, location: Location, connection: Client, pages: paging.Pages
) -> tuple[View, bool]:
    target = location.target
    entry_id = (
        int(target.removeprefix("entry/")) if target.startswith("entry/") else None
    )
    batch = view.items
    start = 0
    while True:
        cursor = next(
            (i for i, item in enumerate(batch, start) if item_key(item) == target), None
        )
        if (
            cursor is not None
            or not view.more
            or (batch and not target and len(view.items) > location.cursor)
        ):
            break
        match batch, entry_id:
            case [*_, Entry(id=last)], int(identifier) if last < identifier:
                break
        start = len(view.items)
        batch = await paging.read_page(view, pages=pages, connection=connection)
        view = paging.extend_view(view, items=batch)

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
    if cursor is None:
        cursor = max(0, min(location.cursor, len(view.items) - 1))
    return replace(view, cursor=cursor, offset=location.offset), found


async def restore(saved: Bookmark, *, connection: Client) -> tuple[State, paging.Pages]:
    state = initialize(catalog.root())
    pages: paging.Pages = {}
    found = False
    for location in saved.locations:
        view, found = await _locate(
            state.stack[-1], location=location, connection=connection, pages=pages
        )
        state = replace(state, stack=(*state.stack[:-1], view))
        state = apply_entry_statuses(state, items=view.items)
        if not found:
            break
        if len(state.stack) < len(saved.locations):
            item = selected(view)
            if not isinstance(item, catalog.Folder):
                found = False
                break
            child = preview_view(state, folder=item)
            state = replace(state, stack=(*state.stack, child))

    return (
        replace(
            state,
            reading=found
            and saved.reading
            and isinstance(selected(state.stack[-1]), Entry),
            scroll=saved.scroll if found else 0,
            message="" if found else "↩ Saved item unavailable",
        ),
        pages,
    )
