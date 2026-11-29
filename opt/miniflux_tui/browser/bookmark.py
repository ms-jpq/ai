from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from http import HTTPStatus
from json import dump, loads
from pathlib import Path
from re import fullmatch
from tempfile import NamedTemporaryFile
from typing import Self
from urllib.error import HTTPError

from ..api import endpoints
from ..api.client import Client
from ..api.data import Category, Entry, Feed
from . import paging
from .catalog import Folder, Item, root
from .state import (
    State,
    View,
    apply_entry_statuses,
    initialize,
    preview_view,
    selected,
)


@dataclass(frozen=True, slots=True)
class Location:
    target: str
    cursor: int
    offset: int

    @classmethod
    def parse(cls, value: object) -> Self:
        match value:
            case {
                "target": str(target),
                "cursor": int(cursor),
                "offset": int(offset),
            } if fullmatch(
                r"(?:all|unread|history|categories|(?:entry|category|feed)/-?[0-9]+)?",
                target,
            ):
                return cls(
                    target=target,
                    cursor=cursor,
                    offset=offset,
                )
        raise ValueError("Invalid bookmark location")


@dataclass(frozen=True, slots=True)
class Bookmark:
    locations: tuple[Location, ...]
    reading: bool
    scroll: int

    @classmethod
    def parse(cls, value: object) -> Self:
        match value:
            case {
                "version": 2,
                "locations": list(locations),
                "reading": bool(reading),
                "scroll": int(scroll),
            }:
                return cls(
                    locations=tuple(map(Location.parse, locations)),
                    reading=reading,
                    scroll=scroll,
                )
        raise ValueError("Invalid bookmark")


def item_key(item: Item | None) -> str:
    match item:
        case Entry(id=identifier):
            return f"entry/{identifier}"
        case Folder(source=Category(id=identifier)):
            return f"category/{identifier}"
        case Folder(source=Feed(id=identifier)):
            return f"feed/{identifier}"
        case Folder(source=str(source)):
            return source
        case _:
            return ""


def _location(view: View) -> Location:
    return Location(
        target=item_key(selected(view)),
        cursor=view.cursor,
        offset=view.offset,
    )


def capture(state: State) -> Bookmark:
    return Bookmark(
        locations=tuple(map(_location, state.stack)),
        reading=state.reading,
        scroll=state.scroll,
    )


def path(url: str) -> Path:
    name = sha256(url.rstrip("/").encode()).hexdigest() + ".json"
    return Path(__file__).resolve().parents[3] / "var" / "miniflux-tui" / name


def read(file: Path) -> Bookmark | None:
    with suppress(FileNotFoundError, ValueError):
        return Bookmark.parse(loads(file.read_text(encoding="utf-8")))
    return None


def write(file: Path, *, bookmark: Bookmark) -> None:
    payload = {"version": 2, **asdict(bookmark)}
    file.parent.mkdir(parents=True, exist_ok=True)
    temporary = NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=file.parent, delete=False
    )
    temporary_path = Path(temporary.name)
    try:
        with temporary:
            dump(payload, temporary, ensure_ascii=False, separators=(",", ":"))
        temporary_path.replace(file)
    finally:
        temporary_path.unlink(missing_ok=True)


def checkpoint(state: State, *, file: Path, previous: Bookmark | None) -> Bookmark:
    saved = capture(state)
    if saved != previous:
        write(file, bookmark=saved)
    return saved


async def _locate(
    view: View, *, location: Location, connection: Client, page_size: int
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
        batch = await paging.fetch(view, page_size=page_size, connection=connection)
        view = paging.extend_view(view, items=batch, page_size=page_size)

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


async def restore(saved: Bookmark, *, connection: Client, page_size: int) -> State:
    state = initialize(root())
    found = False
    for location in saved.locations:
        view, found = await _locate(
            state.stack[-1],
            location=location,
            connection=connection,
            page_size=page_size,
        )
        state = replace(state, stack=(*state.stack[:-1], view))
        state = apply_entry_statuses(state, items=view.items)
        if not found:
            break
        if len(state.stack) < len(saved.locations):
            item = selected(view)
            if not isinstance(item, Folder):
                found = False
                break
            child = preview_view(state, folder=item)
            state = replace(state, stack=(*state.stack, child))

    return replace(
        state,
        reading=found
        and saved.reading
        and isinstance(selected(state.stack[-1]), Entry),
        scroll=saved.scroll if found else 0,
        message="" if found else "↩ Saved item unavailable",
    )
