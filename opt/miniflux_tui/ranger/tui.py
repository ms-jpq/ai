from collections.abc import Iterable, Iterator, Sequence
from curses import (
    A_ALTCHARSET,
    A_BOLD,
    A_CHARTEXT,
    A_ITALIC,
    A_UNDERLINE,
    doupdate,
    newpad,
    tigetstr,
    window,
)
from dataclasses import dataclass
from itertools import accumulate, groupby, islice, pairwise
from sys import stdout
from unicodedata import category


@dataclass(frozen=True, slots=True)
class Style:
    attrs: int = 0
    url: str = ""


type Span = tuple[str, Style]
type Row = Iterable[Span]
type Rectangle = tuple[int, int, int, int]

NORMAL = Style()
LINE_ART = Style(A_ALTCHARSET)


def _line_glyph(char: str) -> int:
    match char:
        case "-":
            from curses import ACS_HLINE

            return ACS_HLINE
        case "|":
            from curses import ACS_VLINE

            return ACS_VLINE
        case _:
            assert False, char


def _line_output(text: str) -> str:
    def runs() -> Iterator[str]:
        for char, group in groupby(text):
            count = sum(1 for _ in group)
            if char in "-|":
                glyph = _line_glyph(char)
                mapped = chr(glyph & A_CHARTEXT) * count
                if not glyph & A_ALTCHARSET:
                    yield mapped
                    continue
                enter, leave = tigetstr("smacs"), tigetstr("rmacs")
                if (
                    enter
                    and leave
                    and enter.isascii()
                    and leave.isascii()
                    and mapped.isascii()
                ):
                    yield enter.decode("ascii") + mapped + leave.decode("ascii")
                    continue
            yield char * count

    return "".join(runs())


def visible_char(char: str) -> str:
    return " " if category(char) in {"Cc", "Cs"} else char


def centered_column(rectangle: Rectangle, *, max_width: int, padding: int) -> Rectangle:
    height, width, y, x = rectangle
    span = min(width, max(0, max_width) + 1)
    inset = max(0, min(padding, (height - 1) // 2))
    return height - 2 * inset, span, y + inset, x + (width - max(0, span - 1)) // 2


def layout(
    height: int,
    *,
    width: int,
    ratios: Iterable[int],
    header_rows: int,
    footer_rows: int,
) -> tuple[Rectangle, ...]:
    weights = tuple(max(0, weight) for weight in ratios)
    header_rows = min(header_rows, height)
    footer_rows = min(footer_rows, height - header_rows)
    rows = height - header_rows - footer_rows
    available = max(0, width - max(0, len(weights) - 1))
    total = sum(weights) or 1
    edges = (available * weight // total for weight in accumulate(weights, initial=0))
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
    rows = tuple(map(tuple, islice(lines, height)))
    longest = max((sum(len(text) for text, _ in row) for row in rows), default=0)
    pad = newpad(height, max(width, 2 * longest + 1))
    for row, spans in enumerate(rows):
        pad.move(row, 0)
        for text, style in spans:
            if style == LINE_ART:
                for char in text:
                    if char in "-|":
                        pad.addch(_line_glyph(char))
                    else:
                        pad.addch(char)
            else:
                pad.addstr("".join(map(visible_char, text)), style.attrs)
    pad.resize(height, width - 1)
    pad.overwrite(screen, 0, 0, y, x, y + height - 1, x + width - 2)


def _span_output(span: Span) -> str:
    match span:
        case "", _:
            return ""
        case text, style if style == LINE_ART:
            return _line_output(text)
        case text, Style(style, url) if url:
            text = f"\x1b]8;;{url}\x1b\\{text}\x1b]8;;\x1b\\"
        case text, Style(style):
            ...

    codes = ";".join(
        code
        for flag, code in ((A_BOLD, "1"), (A_ITALIC, "3"), (A_UNDERLINE, "4"))
        if style & flag
    )
    return f"\x1b[{codes}m{text}\x1b[0m" if codes else text


def _ansi_output(rectangle: Rectangle, *, lines: Iterable[Row]) -> str:
    height, width, y, x = rectangle
    if width <= 1 or height <= 0:
        return ""

    def cont() -> Iterator[str]:
        rows = iter(lines)
        yield "\x1b7\x1b[0m"
        for row in range(height):
            yield f"\x1b[{y + row + 1};{x + 1}H"
            yield from map(_span_output, next(rows, ()))
            yield "\x1b[K"
        yield "\x1b8"

    return "".join(cont())


def draw(
    screen: window,
    *,
    rectangles: Sequence[Rectangle],
    contents: Iterable[Iterable[Row]],
    ansi_last_column: bool = False,
    footer_right: str = "",
) -> None:
    screen.erase()
    for rows, span, y, x in rectangles[1:-2]:
        if rows and x + span < rectangles[0][1]:
            screen.vline(y, x + span, _line_glyph("|"), rows)

    output = ""
    for index, (rectangle, lines) in enumerate(zip(rectangles, contents, strict=True)):
        if ansi_last_column and index == len(rectangles) - 2:
            output = _ansi_output(rectangle, lines=lines)
        else:
            _drawbox(screen, rectangle=rectangle, lines=lines)
    height, width, y, x = rectangles[-1]
    if height and footer_right and len(footer_right) <= width:
        screen.insstr(y, x + width - len(footer_right), footer_right, 0)
    screen.noutrefresh()
    doupdate()
    if output:
        stdout.write(output)
        stdout.flush()
