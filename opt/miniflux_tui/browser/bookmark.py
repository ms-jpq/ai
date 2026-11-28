from dataclasses import dataclass
from hashlib import sha256
from json import dump, loads
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal, TypedDict

from ..api.data import Category, Entry, Feed
from .state import Folder, Source, State, View, selected


@dataclass(frozen=True, slots=True)
class Location:
    source: Source | None
    target: Source | int | None
    cursor: int
    offset: int


@dataclass(frozen=True, slots=True)
class Bookmark:
    locations: tuple[Location, ...]
    reading: bool
    scroll: int


class _Category(TypedDict):
    kind: Literal["category"]
    id: int
    title: str


class _Feed(TypedDict):
    kind: Literal["feed"]
    id: int
    title: str
    category_id: int


type _Reference = str | int | _Category | _Feed | None


class _Location(TypedDict):
    source: _Reference
    target: _Reference
    cursor: int
    offset: int


class _Bookmark(TypedDict):
    version: Literal[1]
    locations: list[_Location]
    reading: bool
    scroll: int


def capture(state: State) -> Bookmark:
    def location(view: View) -> Location:
        target: Source | int | None
        match selected(view):
            case Entry(id=identifier):
                target = identifier
            case Folder(source=source):
                target = source
            case None:
                target = None
        return Location(
            source=view.folder.source,
            target=target,
            cursor=view.cursor,
            offset=view.offset,
        )

    return Bookmark(
        locations=tuple(map(location, state.stack)),
        reading=state.reading,
        scroll=state.scroll,
    )


def path(url: str) -> Path:
    name = sha256(url.rstrip("/").encode()).hexdigest() + ".json"
    return Path(__file__).resolve().parents[3] / "var" / "miniflux-tui" / name


def _encode(value: Source | int | None) -> _Reference:
    match value:
        case Category(id=identifier, title=title):
            return {"kind": "category", "id": identifier, "title": title}
        case Feed(id=identifier, title=title, category_id=category_id):
            return {
                "kind": "feed",
                "id": identifier,
                "title": title,
                "category_id": category_id,
            }
        case _:
            return value


def _source(value: object) -> Source | None:
    match value:
        case None | "all" | "unread" | "history" | "categories":
            return value
        case {"kind": "category", "id": int(identifier), "title": str(title)} if (
            type(identifier) is int
        ):
            return Category(id=identifier, title=title)
        case {
            "kind": "feed",
            "id": int(identifier),
            "title": str(title),
            "category_id": int(category_id),
        } if (
            type(identifier) is int and type(category_id) is int
        ):
            return Feed(id=identifier, title=title, category_id=category_id)
        case _:
            raise ValueError("Invalid bookmark source")


def _location(value: object) -> Location:
    match value:
        case {
            "source": source,
            "target": target,
            "cursor": int(cursor),
            "offset": int(offset),
        } if (
            type(cursor) is int and type(offset) is int and cursor >= 0 and offset >= 0
        ):
            return Location(
                source=_source(source),
                target=target if type(target) is int else _source(target),
                cursor=cursor,
                offset=offset,
            )
        case _:
            raise ValueError("Invalid bookmark location")


def read(file: Path) -> Bookmark | None:
    try:
        text = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    match loads(text):
        case {
            "version": int(version),
            "locations": list(locations),
            "reading": bool(reading),
            "scroll": int(scroll),
        } if (
            type(version) is int
            and version == 1
            and locations
            and type(scroll) is int
            and scroll >= 0
        ):
            return Bookmark(
                locations=tuple(map(_location, locations)),
                reading=reading,
                scroll=scroll,
            )
        case _:
            raise ValueError("Invalid bookmark")


def write(file: Path, *, bookmark: Bookmark) -> None:
    payload: _Bookmark = {
        "version": 1,
        "locations": [
            {
                "source": _encode(location.source),
                "target": _encode(location.target),
                "cursor": location.cursor,
                "offset": location.offset,
            }
            for location in bookmark.locations
        ],
        "reading": bookmark.reading,
        "scroll": bookmark.scroll,
    }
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
