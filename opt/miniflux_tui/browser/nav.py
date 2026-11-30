from dataclasses import replace

from ..api.data import Category, Entry, Feed
from .catalog import Folder
from .keymap import Action
from .state import State, View, preview_view, selected, selection


def url(state: State, *, action: Action, base_url: str) -> str:
    if action not in (Action.OPEN_LINK, Action.OPEN_MINIFLUX, Action.OPEN_COMMENTS):
        return ""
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
        case _:
            return ""
    return base_url.rstrip("/") + resource


def _select_cursor(state: State, *, cursor: int) -> State:
    view = replace(state.stack[-1], cursor=cursor)
    return state.update(view=view, scroll=0)


def _move(state: State, *, delta: int, page_size: int) -> State:
    if state.reading:
        return state.update(scroll=max(0, state.scroll + delta))
    view = state.stack[-1]
    count = len(view.items) + (page_size if view.more else 0)
    return _select_cursor(state, cursor=max(0, min(count - 1, view.cursor + delta)))


def update(state: State, *, action: Action, page_size: int = 1) -> State:
    view = state.stack[-1]
    item = selected(view)
    match action:
        case Action.REFRESH:
            if view.folder.children is None:
                view = View(folder=view.folder, items=(), more=True)
            return state.update(
                stack=(*state.stack[:-1], view),
                preview=None,
                anchor=None,
                reading=False,
                scroll=0,
                message="",
            )
        case Action.SELECT_TO_TOP if not state.reading and isinstance(item, Entry):
            return state.update(anchor=0)
        case Action.CANCEL:
            return state.update(anchor=None)
        case Action.VISUAL if not state.reading:
            anchor = (
                view.cursor
                if state.anchor is None and isinstance(item, Entry)
                else None
            )
            return state.update(anchor=anchor)
        case Action.TOGGLE_READ if state.anchor is not None:
            marked = selection(state)
            identifiers = {
                item.id
                for item in view.items[marked.start : marked.stop]
                if isinstance(item, Entry)
            }
            return state.update(read=state.read ^ identifiers, anchor=None)
        case Action.BACK:
            ascend = not state.reading and len(state.stack) > 1
            return state.update(
                preview=view if ascend else state.preview,
                reading=False,
                anchor=None,
                scroll=0,
                stack=state.stack[:-1] if ascend else state.stack,
            )
        case Action.QUIT | Action.TOGGLE_READING if state.reading:
            return state.update(reading=False)
        case Action.OPEN | Action.TOGGLE_READING if not state.reading:
            if isinstance(item, Entry):
                return state.update(
                    reading=True, anchor=None, read=state.read | {item.id}
                )
            if isinstance(item, Folder):
                child = preview_view(state, folder=item)
                if not child.items and item.children is not None:
                    return state
                return state.update(scroll=0, anchor=None, stack=(*state.stack, child))
        case Action.DOWN:
            return _move(state, delta=1, page_size=page_size)
        case Action.UP:
            return _move(state, delta=-1, page_size=page_size)
        case Action.PAGE_DOWN:
            return _move(state, delta=page_size, page_size=page_size)
        case Action.PAGE_UP:
            return _move(state, delta=-page_size, page_size=page_size)
        case Action.QUARTER_DOWN:
            return _move(state, delta=max(1, page_size // 4), page_size=page_size)
        case Action.QUARTER_UP:
            return _move(state, delta=-max(1, page_size // 4), page_size=page_size)
        case Action.TOP | Action.BOTTOM:
            if state.reading:
                return state.update(
                    scroll=state.scroll_end if action == Action.BOTTOM else 0
                )
            cursor = max(0, len(view.items) - 1) if action == Action.BOTTOM else 0
            return state.update(view=replace(view, cursor=cursor))
        case Action.TOGGLE_READ if isinstance(item, Entry):
            return state.update(read=state.read ^ {item.id})
        case Action.READ_NEXT if not isinstance(item, Entry):
            return state
        case Action.READ_NEXT | Action.MARK_AND_DOWN | Action.MARK_AND_UP:
            cursor = view.cursor + (-1 if action == Action.MARK_AND_UP else 1)
            if isinstance(item, Entry):
                state = state.update(read=state.read | {item.id})
            if not 0 <= cursor < len(view.items):
                return state.update(message="⊣") if item is not None else state
            dest = view.items[cursor]
            if action == Action.READ_NEXT and state.reading and isinstance(dest, Entry):
                state = state.update(read=state.read | {dest.id})
            return _select_cursor(state, cursor=cursor)
    return state
