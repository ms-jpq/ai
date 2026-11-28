from collections.abc import Iterable, Iterator, Sequence
from contextlib import closing
from curses import A_BOLD, A_ITALIC, A_UNDERLINE
from html.parser import HTMLParser
from itertools import groupby, islice
from operator import itemgetter
from os import linesep
from textwrap import wrap
from urllib.parse import urljoin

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
            yield char, style
        prev_space = is_space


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
            yield _spans(pairs[start : start + len(line)])
            start += len(line)


def _parse(html: str, *, base_url: str) -> Iterator[Span]:
    parts: list[Span] = []
    stack: list[tuple[str, Style, str | None]] = []
    hidden = 0

    def close_tags(index: int) -> None:
        for _, _, href in reversed(stack[index:]):
            if href and href.strip():
                parts.append(
                    (
                        linesep + urljoin(base_url, href.strip()) + linesep,
                        Style(A_ITALIC),
                    )
                )
        del stack[index:]

    class _HTML(HTMLParser):
        def close(self) -> None:
            super().close()
            close_tags(0)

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
                    _, style, _ = stack[-1] if stack else ("", NORMAL, None)
                    href = dict(attrs).get("href") if tag == "a" else None
                    stack.append((tag, Style(style | _STYLES[tag]), href))

        def handle_endtag(self, tag: str) -> None:
            nonlocal hidden
            if tag in _HIDDEN_TAGS:
                hidden = max(0, hidden - 1)
            elif not hidden:
                if tag in _BLOCK_TAGS:
                    parts.append((linesep, NORMAL))
                for index in range(len(stack) - 1, -1, -1):
                    opened_tag, _, _ = stack[index]
                    if opened_tag == tag:
                        close_tags(index)
                        break

        def handle_data(self, data: str) -> None:
            if not hidden:
                _, style, _ = stack[-1] if stack else ("", NORMAL, None)
                parts.append((data, style))

    with closing(_HTML()) as parser:
        parser.feed(html)

    yield from parts


def rows(html: str, *, width: int, base_url: str = "") -> Iterator[Row]:
    yield from _wrap(_parse(html, base_url=base_url), width=width)
