from collections.abc import Iterable, Iterator
from curses import A_BOLD, A_DIM, A_REVERSE, window
from itertools import chain, islice, repeat

from ..api.data import Entry
from ..ranger.tui import NORMAL, Rectangle, Row, Style, layout
from ..ranger.tui import render as draw
from . import spinner
from .html import rows as html_rows
from .state import Folder, State, View, fit, preview_view, selected, selection, unread


def _reading_rectangle(rectangle: Rectangle, *, reading_width: int) -> Rectangle:
    height, width, y, x = rectangle
    span = min(width, reading_width + 1)
    return height, span, y, x + (width - max(0, span - 1)) // 2


def _listing(
    view: View,
    *,
    read: frozenset[int],
    height: int,
    selected_style: Style | None = None,
    loading: bool = False,
    marked: range = range(0),
) -> Iterator[Row]:
    placeholder = spinner.frame() if view.loading else "…"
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
            selected_style=Style(A_REVERSE if active else A_BOLD),
            loading=active and view.more,
            marked=selection(state) if active else range(0),
        )
    yield preview


def render(
    screen: window,
    *,
    state: State,
    reading_width: int,
    column_ratios: tuple[int, int, int],
) -> tuple[State, int]:
    view = state.stack[-1]
    item = selected(view)
    breadcrumb = " / ".join(item.folder.title for item in state.stack)
    if state.reading and isinstance(item, Entry):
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
    ratios = (
        (1,)
        if state.reading
        else column_ratios if len(state.stack) > 1 else column_ratios[1:]
    )
    rectangles = layout(
        height,
        width=width,
        ratios=ratios,
        header=header,
        footer=footer,
    )
    if state.reading:
        first, article, last = rectangles
        rectangles = (
            first,
            _reading_rectangle(article, reading_width=reading_width),
            last,
        )
    *_, (rows, span, _, _), _ = rectangles
    rows, span = max(1, rows), max(1, span - 1)
    article_rows = (
        tuple(html_rows(item.content, width=span, base_url=item.url))
        if isinstance(item, Entry)
        else None
    )
    state = fit(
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
        text = spinner.frame() if view.loading else "∅"
        preview = (((text, Style(A_DIM) if view.loading else NORMAL),),)

    draw(
        screen,
        rectangles=rectangles,
        contents=(
            (header, preview, footer)
            if state.reading
            else (header, *_columns(state, height=rows, preview=preview), footer)
        ),
    )
    return state, rows
