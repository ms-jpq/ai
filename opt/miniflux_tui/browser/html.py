from collections.abc import Iterable, Iterator, Sequence
from contextlib import closing
from curses import A_BOLD, A_ITALIC, A_UNDERLINE
from html.parser import HTMLParser
from itertools import groupby, islice
from operator import itemgetter
from os import linesep
from textwrap import wrap
from unicodedata import category, east_asian_width
from urllib.parse import urljoin, urlsplit

from ..ranger.tui import NORMAL, Row, Span, Style

_VOID_TAGS = frozenset({"br"})
_BLOCK_TAGS = {
    **{tag: NORMAL for tag in ("p", "div", "li", "blockquote", "pre")},
    **{tag: Style(A_BOLD) for tag in ("h1", "h2", "h3", "h4", "h5", "h6")},
}
_STYLES = _BLOCK_TAGS | {
    "b": Style(A_BOLD),
    "strong": Style(A_BOLD),
    "i": Style(A_ITALIC),
    "em": Style(A_ITALIC),
    "a": Style(A_UNDERLINE),
    "u": Style(A_UNDERLINE),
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
            yield " " if category(char) in {"Cc", "Cs"} else char, style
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


def _wrap(spans: Iterable[Span], *, width: int) -> Iterator[Row]:
    parts = tuple(spans)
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
    try:
        target = urljoin(base_url, href.strip()).replace(" ", "%20")
        if urlsplit(target).scheme in {"http", "https", "mailto"}:
            return target
    except ValueError:
        pass
    return ""


def _parse(html: str, *, base_url: str) -> Iterator[Span]:
    parts: list[Span] = []
    stack: list[tuple[str, Style]] = []
    hidden = 0

    class _HTML(HTMLParser):
        def handle_starttag(
            self, tag: str, attrs: list[tuple[str, str | None]]
        ) -> None:
            nonlocal hidden
            if tag in _HIDDEN_TAGS:
                hidden += 1
            elif not hidden:
                if tag in _VOID_TAGS or tag in _BLOCK_TAGS:
                    parts.append((linesep, NORMAL))
                if tag in _STYLES:
                    style = stack[-1][1] if stack else NORMAL
                    url = (
                        _target(dict(attrs).get("href") or "", base_url=base_url)
                        if tag == "a"
                        else style.url
                    )
                    stack.append((tag, Style(style.attrs | _STYLES[tag].attrs, url)))

        def handle_endtag(self, tag: str) -> None:
            nonlocal hidden
            if tag in _HIDDEN_TAGS:
                hidden = max(0, hidden - 1)
            elif not hidden:
                if tag in _BLOCK_TAGS:
                    parts.append((linesep, NORMAL))
                for index in range(len(stack) - 1, -1, -1):
                    opened_tag, _ = stack[index]
                    if opened_tag == tag:
                        del stack[index:]
                        break

        def handle_data(self, data: str) -> None:
            if not hidden:
                parts.append((data, stack[-1][1] if stack else NORMAL))

    with closing(_HTML()) as parser:
        parser.feed(html)

    yield from parts


def rows(html: str, *, width: int, base_url: str = "") -> Iterator[Row]:
    yield from _wrap(_parse(html, base_url=base_url), width=width)
