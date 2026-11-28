from collections.abc import Iterable, Sequence
from curses import doupdate, newpad, window
from itertools import accumulate, islice, pairwise
from typing import NewType
from unicodedata import category

Style = NewType("Style", int)
type Span = tuple[str, Style]
type Row = Iterable[Span]
type Rectangle = tuple[int, int, int, int]

NORMAL = Style(0)


def layout(
    height: int,
    *,
    width: int,
    ratios: Iterable[int],
    header: Sequence[Row],
    footer: Sequence[Row],
) -> tuple[Rectangle, ...]:
    weights = tuple(ratios)
    header_rows = min(len(header), height)
    footer_rows = min(len(footer), height - header_rows)
    rows = height - header_rows - footer_rows
    available = max(0, width - max(0, len(weights) - 1))
    total = sum(weights) or 1
    edges = tuple(
        available * weight // total for weight in accumulate(weights, initial=0)
    )
    return (
        (header_rows, width, 0, 0),
        *(
            (rows, end - start, header_rows, start + index)
            for index, (start, end) in enumerate(pairwise(edges))
        ),
        (footer_rows, width, height - footer_rows, 0),
    )


def _drawbox(screen: window, *, rectangle: Rectangle, lines: Iterable[Row]) -> None:
    height, width, y, x = rectangle
    if height <= 0 or width <= 1:
        return
    rows = tuple(
        tuple(
            (
                "".join(
                    " " if category(char) in {"Cc", "Cs"} else char for char in text
                ),
                style,
            )
            for text, style in spans
        )
        for spans in islice(lines, height)
    )
    capacity = max(
        (2 * sum(len(text) for text, _ in row) + 1 for row in rows), default=1
    )
    pad = newpad(height, max(width, capacity))
    for row, spans in enumerate(rows):
        pad.move(row, 0)
        for text, style in spans:
            pad.addstr(text, style)
    pad.resize(height, width - 1)
    pad.overwrite(screen, 0, 0, y, x, y + height - 1, x + width - 2)


def render(
    screen: window,
    *,
    rectangles: Sequence[Rectangle],
    contents: Iterable[Iterable[Row]],
) -> None:
    from curses import ACS_VLINE

    screen.erase()
    for rows, span, y, x in rectangles[1:-2]:
        if rows and x + span < rectangles[0][1]:
            screen.vline(y, x + span, ACS_VLINE, rows)

    for rectangle, lines in zip(rectangles, contents, strict=True):
        _drawbox(screen, rectangle=rectangle, lines=lines)
    screen.noutrefresh()
    doupdate()
