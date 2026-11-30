from collections.abc import Iterable, Iterator
from curses import A_BOLD, A_DIM, A_REVERSE, window
from dataclasses import replace
from functools import lru_cache
from itertools import chain, islice, repeat
from typing import TypedDict, Unpack

from ..api.data import Entry
from ..ranger.html import rows as html_rows
from ..ranger.html import wrap_spans
from ..ranger.tui import (
    LINE_ART,
    NORMAL,
    Rectangle,
    Row,
    Span,
    Style,
    centered_column,
    draw,
    layout,
)
from . import spinner
from .catalog import Folder
from .state import State, View, preview_view, selected, selection, unread


class DisplayOptions(TypedDict):
    reading_width: int
    reading_padding: int
    scrolloff: int
    column_ratios: tuple[int, int, int]


@lru_cache(maxsize=1)
def _article_rows(
    content: str, *, title: str, width: int, base_url: str
) -> tuple[tuple[Span, ...], ...]:
    body = html_rows(content, width=width, base_url=base_url)
    if not (headline := " ".join(title.split())):
        return body
    lines = wrap_spans(((headline, Style(A_BOLD)),), width=width)
    rule = (("-" * width, LINE_ART),)
    return (*map(tuple, islice(lines, 2)), (), rule, (), *body)


def _fit_view(view: View, *, height: int, margin: int) -> View:
    first = view.cursor - height + margin + 1
    last = min(view.cursor - margin, len(view.items) - (0 if view.more else height))
    return replace(view, offset=max(0, min(max(view.offset, first), last)))


def _fit(
    state: State, *, height: int, scrolloff: int, article_height: int | None
) -> State:
    margin = min(max(0, scrolloff), (height - 1) // 2)

    scroll_end = max(0, (article_height or 0) - height)
    return state.update(
        stack=tuple(
            _fit_view(view, height=height, margin=margin) for view in state.stack
        ),
        scroll_end=scroll_end,
        scroll=(
            state.scroll
            if article_height is None
            else max(0, min(state.scroll, scroll_end))
        ),
    )


def _listing(
    view: View,
    *,
    read: frozenset[int],
    height: int,
    selected_style: Style | None,
    placeholders: bool,
    loading: bool,
    marked: range,
) -> Iterator[Row]:
    placeholder = spinner.frame() if loading else "…"
    items = chain(view.items, repeat(None, height if placeholders else 0))
    offset = view.offset if selected_style is not None else 0
    for index, item in enumerate(islice(items, offset, None), start=offset):
        style = (selected_style or NORMAL) if index == view.cursor else NORMAL
        if index in marked:
            style = Style(
                style.attrs | A_REVERSE | (A_BOLD if index == view.cursor else 0)
            )
        match item:
            case Folder(title=title):
                text = f"{title}/"
            case Entry(id=identifier, title=title):
                text = f"{'○' if identifier in read else '●'} {title}"
            case None:
                text = placeholder
                style = Style(A_DIM)
        yield ((text, style),)


def _listings(
    state: State, *, height: int, loading: frozenset[object]
) -> Iterator[Iterable[Row]]:
    current = state.stack[-1]
    for view in state.stack[-2:]:
        active = view is current
        yield _listing(
            view,
            read=state.read,
            height=height,
            selected_style=Style(A_REVERSE if active else A_BOLD),
            placeholders=active and view.more,
            loading=view.token in loading,
            marked=selection(state) if active else range(0),
        )


def measure(
    size: tuple[int, int],
    *,
    state: State,
    **display: Unpack[DisplayOptions],
) -> tuple[Rectangle, ...]:
    height, width = size
    column_ratios = display["column_ratios"]
    ratios: tuple[int, ...]
    match state.reading, len(state.stack):
        case True, _:
            ratios = (1,)
        case False, 1:
            ratios = column_ratios[1:]
        case _:
            ratios = column_ratios
    rectangles = layout(
        height,
        width=width,
        ratios=ratios,
        header_rows=1,
        footer_rows=1,
    )
    if state.reading:
        first, article, last = rectangles
        return (
            first,
            centered_column(
                article,
                max_width=display["reading_width"],
                padding=display["reading_padding"],
            ),
            last,
        )
    return rectangles


def page_size(rectangles: tuple[Rectangle, ...]) -> tuple[int, int]:
    *_, (height, width, _, _), _ = rectangles
    return max(1, height), max(1, width - 1)


def render(
    screen: window,
    *,
    state: State,
    rectangles: tuple[Rectangle, ...] | None = None,
    loading: frozenset[object] = frozenset(),
    **display: Unpack[DisplayOptions],
) -> tuple[State, int]:
    if rectangles is None:
        rectangles = measure(screen.getmaxyx(), state=state, **display)
    view = state.stack[-1]
    item = selected(view)
    breadcrumb = " / ".join(view.folder.title for view in state.stack)
    header = (((breadcrumb, Style(A_BOLD)),),)
    footer = (
        (
            (f"Σ {len(view.items)} | ● {unread(state)}", NORMAL),
            (f" | {state.message}" if state.message else "", NORMAL),
        ),
    )
    rows, span = page_size(rectangles)
    article_rows = (
        _article_rows(
            item.content,
            title=item.title if state.reading else "",
            width=span,
            base_url=item.url,
        )
        if isinstance(item, Entry)
        else None
    )
    state = _fit(
        state,
        scrolloff=display["scrolloff"],
        height=rows,
        article_height=len(article_rows) if article_rows is not None else None,
    )
    progress = (
        f"{100 * state.scroll // state.scroll_end}%"
        if state.reading and state.scroll_end
        else ""
    )
    preview: Iterable[Row]

    if article_rows is not None:
        preview = islice(article_rows, state.scroll, None)
    elif isinstance(item, Folder):
        folder_view = preview_view(state, folder=item)
        preview = _listing(
            folder_view,
            read=state.read,
            height=rows,
            placeholders=folder_view.more,
            loading=folder_view.token in loading,
            selected_style=None,
            marked=range(0),
        )
    else:
        indicator = (
            (spinner.frame(), Style(A_DIM)) if view.token in loading else ("∅", NORMAL)
        )
        preview = ((indicator,),)

    article_rectangle = rectangles[-2] if article_rows is not None else None
    if (
        state.article_rectangle is not None
        and state.article_rectangle != article_rectangle
    ):
        screen.redrawwin()
    draw(
        screen,
        rectangles=rectangles,
        footer_right=progress,
        ansi_last_column=article_rows is not None,
        contents=(
            header,
            *(() if state.reading else _listings(state, height=rows, loading=loading)),
            preview,
            footer,
        ),
    )
    return state.update(article_rectangle=article_rectangle), rows
