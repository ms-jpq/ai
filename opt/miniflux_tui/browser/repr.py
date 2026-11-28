from collections.abc import Iterable, Iterator
from curses import A_BOLD, A_DIM, A_REVERSE, window
from dataclasses import replace
from itertools import chain, islice, repeat
from time import monotonic

from ..api.data import Entry
from ..ranger.tui import NORMAL, Row, Style, layout
from ..ranger.tui import render as draw
from .html import rows as html_rows
from .state import Folder, State, View, preview_view, selected, selection, unread

_SCROLL_OFF = 3
_SPINNER = ("", "", "", "")
FRAME_INTERVAL = 0.1


def _loading_frame() -> str:
    return _SPINNER[int(monotonic() / FRAME_INTERVAL) % len(_SPINNER)] + " "


def _fit(state: State, *, height: int, article_height: int | None = None) -> State:
    margin = min(_SCROLL_OFF, (height - 1) // 2)

    def fit_view(view: View) -> View:
        first = view.cursor - height + margin + 1
        last = min(view.cursor - margin, len(view.items) - (0 if view.more else height))
        return replace(view, offset=max(0, min(max(view.offset, first), last)))

    return replace(
        state,
        stack=tuple(map(fit_view, state.stack)),
        scroll_end=max(0, article_height - height) if article_height is not None else 0,
        scroll=(
            state.scroll
            if article_height is None
            else min(state.scroll, max(0, article_height - height))
        ),
    )


def _listing(
    view: View,
    *,
    read: frozenset[int],
    height: int,
    selected_style: Style | None = None,
    loading: bool = False,
    marked: range = range(0),
) -> Iterator[Row]:
    placeholder = _loading_frame() if view.loading else "…"
    items = chain(view.items, repeat(None, height if loading else 0))
    offset = view.offset if selected_style is not None else 0
    for index, item in enumerate(islice(items, offset, None), start=offset):
        style = (selected_style or NORMAL) if index == view.cursor else NORMAL
        if index in marked:
            style = Style(style | A_REVERSE | (A_BOLD if index == view.cursor else 0))
        match item:
            case Folder(title=title):
                text = f"{title}/"
            case Entry(id=identifier, title=title):
                text = f"{'○' if identifier in read else '●'} {title}"
            case None:
                text = placeholder
                style = Style(A_DIM)
        yield ((text, style),)


def _columns(
    state: State, *, height: int, preview: Iterable[Row]
) -> Iterator[Iterable[Row]]:
    current = state.stack[-1]
    for view in state.stack[-2:]:
        active = view is current
        yield _listing(
            view,
            read=state.read,
            height=height,
            selected_style=Style(A_REVERSE if active and not state.reading else A_BOLD),
            loading=active and view.more,
            marked=selection(state) if active else range(0),
        )
    yield preview


def render(screen: window, *, state: State) -> tuple[State, int]:
    view = state.stack[-1]
    breadcrumb = " / ".join(item.folder.title for item in state.stack)
    if state.reading and isinstance(item := selected(view), Entry):
        breadcrumb = f"{breadcrumb} / {item.title}"
    header = (((breadcrumb, Style(A_BOLD)),),)
    footer = (
        (
            (
                f"Σ {len(view.items)} | ● {unread(state)}",
                NORMAL,
            ),
            (f" | {state.message}" if state.message else "", NORMAL),
        ),
    )
    height, width = screen.getmaxyx()
    ratios = (1, 3, 5) if len(state.stack) > 1 else (3, 5)
    rectangles = layout(
        height,
        width=width,
        ratios=ratios,
        header=header,
        footer=footer,
    )
    *_, (rows, span, _, _), _ = rectangles
    rows, span = max(1, rows), max(1, span - 1)
    item = selected(view)
    article_rows = (
        tuple(html_rows(item.content, width=span)) if isinstance(item, Entry) else None
    )
    state = _fit(
        state,
        height=rows,
        article_height=len(article_rows) if article_rows is not None else None,
    )
    preview: Iterable[Row]

    if article_rows is not None:
        preview = islice(article_rows, state.scroll, None)
    elif (folder_view := preview_view(state)) is not None:
        preview = _listing(
            folder_view,
            read=state.read,
            height=rows,
            loading=folder_view.more,
        )
    else:
        text = _loading_frame() if view.loading else "∅"
        preview = (((text, Style(A_DIM) if view.loading else NORMAL),),)

    draw(
        screen,
        rectangles=rectangles,
        contents=(header, *_columns(state, height=rows, preview=preview), footer),
    )
    return state, rows
