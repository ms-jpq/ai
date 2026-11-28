from dataclasses import dataclass
from typing import Literal

type Status = Literal["read", "unread"]


@dataclass(frozen=True, slots=True)
class Category:
    id: int
    title: str


@dataclass(frozen=True, slots=True)
class Feed:
    id: int
    title: str
    category_id: int


@dataclass(frozen=True, slots=True)
class Entry:
    id: int
    title: str
    content: str
    status: Status
    feed_title: str
    url: str = ""
    comments_url: str = ""


def parse_array(value: object) -> list[object]:
    match value:
        case list():
            return value
        case _:
            assert False, value


def parse_category(value: object) -> Category:
    match value:
        case {"id": int(id), "title": str(title)}:
            return Category(id=id, title=title)
        case _:
            assert False, value


def parse_feed(value: object) -> Feed:
    match value:
        case {
            "id": int(id),
            "title": str(title),
            "category": {"id": int(category)},
        }:
            return Feed(id=id, title=title, category_id=category)
        case _:
            assert False, value


def parse_entry(value: object) -> Entry:
    match value:
        case {
            "id": int(id),
            "title": str(title),
            "content": str(content),
            "status": ("read" | "unread") as status,
            "feed": {"title": str(feed)},
            **links,
        }:
            match links.get("url", ""), links.get("comments_url", ""):
                case str(url), str(comments_url):
                    ...
                case invalid:
                    assert False, invalid
            return Entry(
                id=id,
                title=title,
                content=content,
                status=status,
                feed_title=feed,
                url=url,
                comments_url=comments_url,
            )
        case _:
            assert False, value
