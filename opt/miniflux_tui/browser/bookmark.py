from contextlib import suppress
from dataclasses import asdict, dataclass
from hashlib import sha256
from json import JSONDecodeError, dump, loads
from pathlib import Path
from re import fullmatch
from tempfile import NamedTemporaryFile
from typing import Self

from ..api.data import Category, Entry, Feed
from .catalog import Folder, Item
from .state import State, View, selected


@dataclass(frozen=True, slots=True)
class Location:
    target: str
    cursor: int
    offset: int

    @classmethod
    def parse(cls, value: object) -> Self | None:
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
        return None


@dataclass(frozen=True, slots=True)
class Bookmark:
    locations: tuple[Location, ...]
    reading: bool
    scroll: int

    @classmethod
    def parse(cls, value: object) -> Self | None:
        match value:
            case {
                "version": 2,
                "locations": list(locations),
                "reading": bool(reading),
                "scroll": int(scroll),
            }:
                parsed = []
                for item in locations:
                    if (location := Location.parse(item)) is None:
                        return None
                    parsed.append(location)
                return cls(
                    locations=tuple(parsed),
                    reading=reading,
                    scroll=scroll,
                )
        return None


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


def capture(state: State) -> Bookmark:
    def location(view: View) -> Location:
        return Location(
            target=item_key(selected(view)),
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


def read(file: Path) -> Bookmark | None:
    with suppress(FileNotFoundError, JSONDecodeError, UnicodeDecodeError):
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
