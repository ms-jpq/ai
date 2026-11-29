from collections.abc import Iterable, Iterator, Sequence
from contextlib import closing, suppress
from curses import A_BOLD, A_ITALIC, A_UNDERLINE
from dataclasses import dataclass
from html.parser import HTMLParser
from itertools import groupby, islice
from operator import itemgetter
from textwrap import wrap
from unicodedata import category, east_asian_width
from urllib.parse import urljoin, urlsplit

from .tui import LINE_ART, NORMAL, Row, Span, Style, visible_char

_BLOCK_TAGS = {
    **dict.fromkeys(("p", "div", "ul", "ol", "li", "blockquote", "pre"), 0),
    **dict.fromkeys(("h1", "h2", "h3", "h4", "h5", "h6"), A_BOLD),
}
_ATTRS = _BLOCK_TAGS | {
    "b": A_BOLD,
    "strong": A_BOLD,
    "i": A_ITALIC,
    "em": A_ITALIC,
    "a": A_UNDERLINE,
    "u": A_UNDERLINE,
}
_HIDDEN_TAGS = frozenset({"script", "style"})


def _spans(characters: Sequence[Span]) -> Iterator[Span]:
    for style, group in groupby(characters or (("", NORMAL),), key=itemgetter(1)):
        yield "".join(char for char, _ in group), style


def _normalize(characters: Iterable[Span]) -> Iterator[Span]:
    prev_space = True
    for char, style in characters:
        if is_space := char.isspace():
            if not prev_space:
                yield " ", style
        else:
            yield visible_char(char), style
        prev_space = is_space


def _cell_rows(pairs: Sequence[Span], *, width: int) -> Iterator[Row]:
    row: list[Span] = []
    used = 0
    for char, style in pairs:
        if char == "\ufe0f":
            cells = 1
        elif category(char) in {"Mn", "Me", "Cf"}:
            cells = 0
        else:
            cells = 2 if east_asian_width(char) in {"W", "F"} else 1
        if cells > width:
            char, cells = "�", 1
        if used + cells > width:
            yield _spans(row)
            row = []
            used = 0
        row.append((char, style))
        used += cells
    yield _spans(row)


def wrap_spans(parts: Sequence[Span], *, width: int) -> Iterator[Row]:
    text = "".join(text for text, _ in parts)
    offset = len(text) - len(text.lstrip())
    characters = islice(
        ((char, style) for text, style in parts for char in text), offset, None
    )

    for paragraph in text.strip().splitlines(keepends=True) or ("",):
        pairs = tuple(_normalize(islice(characters, len(paragraph))))
        normalized = "".join(char for char, _ in pairs)
        start = 0

        for line in wrap(normalized, width=width) or ("",):
            while start < len(normalized) and normalized[start] == " ":
                start += 1
            yield from _cell_rows(pairs[start : start + len(line)], width=width)
            start += len(line)


def _target(href: str, *, base_url: str) -> str:
    if not href.strip() or any(
        category(char) in {"Cc", "Cs"} for char in href + base_url
    ):
        return ""
    with suppress(ValueError):
        target = urljoin(base_url, href.strip()).replace(" ", "%20")
        if urlsplit(target).scheme in {"http", "https", "mailto"}:
            return target
    return ""


@dataclass(slots=True)
class _Tag:
    name: str
    style: Style
    prefix: str = ""
    number: int = 0


def _marker(tag: str, *, stack: Sequence[_Tag]) -> str:
    match tag:
        case "blockquote":
            return "| "
        case "li":
            for parent in reversed(stack):
                match parent.name:
                    case "ol":
                        parent.number += 1
                        return f"{parent.number}. "
                    case "ul":
                        break
            return "• "
        case _:
            return ""


def _code(parts: Sequence[Span], *, width: int) -> Iterator[Row]:
    line: list[Span] = []
    for text, style in parts:
        for char in text:
            match char:
                case "\n":
                    yield from _cell_rows(line, width=width)
                    line.clear()
                case "\t":
                    line.extend([(" ", style)] * (4 - len(line) % 4))
                case _:
                    line.append((visible_char(char), style))
    if line:
        yield from _cell_rows(line, width=width)


def rows(html: str, *, width: int, base_url: str = "") -> tuple[tuple[Span, ...], ...]:
    parts: list[Span] = []
    stack: list[_Tag] = []
    output: list[tuple[Span, ...]] = []
    gap = False
    hidden = 0

    def flush(tag: str = "") -> None:
        nonlocal gap
        pre = any(opened.name == "pre" for opened in stack)
        if parts and (pre or any(text.strip() for text, _ in parts)):
            if gap and output:
                output.append((("", NORMAL),))
            gap = False
            limit = max(0, width - 1)
            prefix = "".join(tag.prefix for tag in stack)[:limit]
            for opened in stack:
                if opened.name == "li":
                    opened.prefix = " " * len(opened.prefix)
            continuation = "".join(tag.prefix for tag in stack)[:limit]
            wrap_block = _code if pre else wrap_spans
            for row in wrap_block(parts, width=width - len(prefix)):
                output.append(
                    ((prefix, LINE_ART if "|" in prefix else NORMAL), *row)
                    if prefix
                    else tuple(row)
                )
                prefix = continuation
        parts.clear()
        gap |= tag not in {"li", "div"}

    class _HTML(HTMLParser):
        def handle_starttag(
            self, tag: str, attrs: list[tuple[str, str | None]]
        ) -> None:
            nonlocal hidden
            if tag in _HIDDEN_TAGS:
                hidden += 1
            if hidden:
                return
            if tag == "br":
                parts.append(("\n", NORMAL))
            if tag in _BLOCK_TAGS:
                flush(tag)
            if tag in _ATTRS:
                style = stack[-1].style if stack else NORMAL
                url = (
                    _target(dict(attrs).get("href") or "", base_url=base_url)
                    if tag == "a"
                    else style.url
                )
                stack.append(
                    _Tag(
                        tag,
                        style=Style(style.attrs | _ATTRS[tag], url=url),
                        prefix=_marker(tag, stack=stack),
                    )
                )

        def handle_endtag(self, tag: str) -> None:
            nonlocal hidden
            if tag in _HIDDEN_TAGS:
                hidden = max(0, hidden - 1)
            elif not hidden:
                if tag in _BLOCK_TAGS:
                    flush(tag)
                for index in range(len(stack) - 1, -1, -1):
                    if stack[index].name == tag:
                        del stack[index:]
                        break

        def handle_data(self, data: str) -> None:
            if not hidden:
                if not any(tag.name == "pre" for tag in stack):
                    data = data.replace("\r", " ").replace("\n", " ")
                parts.append((data, stack[-1].style if stack else NORMAL))

    with closing(_HTML()) as parser:
        parser.feed(html)

    flush()
    return tuple(output) if output else tuple(map(tuple, wrap_spans((), width=width)))
