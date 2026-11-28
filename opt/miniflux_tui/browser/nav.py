from collections.abc import AsyncIterator

from ..api import endpoints
from ..api.client import Client
from ..api.data import Category, Entry, Feed
from .keymap import Action
from .state import BATCH_SIZE, Folder, Source, State, selected

_LEGENDS = {"all": "∀", "unread": "●", "history": "○", "categories": "≡"}


def folder(source: Source) -> Folder:
    title = _LEGENDS[source] if isinstance(source, str) else source.title
    return Folder(title=title, children=None, source=source)


def catalog() -> Folder:
    return Folder(
        title="~",
        children=(
            folder("all"),
            folder("unread"),
            folder("history"),
            folder("categories"),
        ),
    )


async def fetch(
    node: Folder, *, connection: Client
) -> AsyncIterator[tuple[Folder | Entry, ...]]:
    source = node.source
    assert source is not None
    nodes: tuple[Category, ...] | tuple[Feed, ...]

    match source:
        case "categories":
            nodes = await endpoints.categories(connection)
        case Category(id=category_id):
            nodes = await endpoints.feeds(connection, category_id=category_id)
        case _:
            resource = (
                f"/v1/feeds/{source.id}/entries"
                if isinstance(source, Feed)
                else "/v1/entries"
            )
            async for items in endpoints.entries(
                connection,
                resource=resource,
                statuses=(
                    ("unread", "read")
                    if source == "all"
                    else ("read",) if source == "history" else ("unread",)
                ),
                limit=BATCH_SIZE,
            ):
                yield items
            return

    yield tuple(map(folder, nodes))


def url(state: State, *, action: Action, base_url: str) -> str | None:
    match selected(state.stack[-1]):
        case Entry(id=identifier, url=original, comments_url=comments):
            match action:
                case Action.OPEN_COMMENTS if comments:
                    return comments
                case Action.OPEN_LINK | Action.OPEN_COMMENTS if original:
                    return original
            section = "history" if identifier in state.read else "unread"
            resource = f"/{section}/entry/{identifier}"
        case Folder(source=Category(id=identifier)):
            resource = f"/category/{identifier}/feeds"
        case Folder(source=Feed(id=identifier)):
            resource = f"/feed/{identifier}/entries"
        case Folder(source="all"):
            resource = "/feeds"
        case Folder(source=("unread" | "history" | "categories") as section):
            resource = f"/{section}"
        case Folder(source=None):
            resource = "/"
        case None:
            return None
    return base_url.rstrip("/") + resource
