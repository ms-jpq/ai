from ..api.data import Category, Entry, Feed
from ..ranger.keymap import Action
from .state import Folder, Source, State, selected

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
