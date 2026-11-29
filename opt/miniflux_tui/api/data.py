from dataclasses import dataclass
from typing import Literal, Self

type Status = Literal["read", "unread"]


@dataclass(frozen=True, slots=True)
class Category:
    id: int
    title: str

    @classmethod
    def parse(cls, value: object) -> Self:
        match value:
            case {"id": int(id), "title": str(title)}:
                return cls(id=id, title=title)
            case _:
                assert False, value


@dataclass(frozen=True, slots=True)
class Feed:
    id: int
    title: str
    category_id: int

    @classmethod
    def parse(cls, value: object) -> Self:
        match value:
            case {
                "id": int(id),
                "title": str(title),
                "category": {"id": int(category)},
            }:
                return cls(id=id, title=title, category_id=category)
            case _:
                assert False, value


@dataclass(frozen=True, slots=True)
class Entry:
    id: int
    title: str
    content: str
    status: Status
    feed_title: str
    url: str = ""
    comments_url: str = ""

    @classmethod
    def parse(cls, value: object) -> Self:
        match value:
            case {
                "id": int(id),
                "title": str(title),
                "content": str(content),
                "status": ("read" | "unread") as status,
                "feed": {"title": str(feed)},
                **links,
            }:
                url = links.get("url")
                comments = links.get("comments_url")
                return cls(
                    id=id,
                    title=title,
                    content=content,
                    status=status,
                    feed_title=feed,
                    url=url if isinstance(url, str) else "",
                    comments_url=comments if isinstance(comments, str) else "",
                )
            case _:
                assert False, value
