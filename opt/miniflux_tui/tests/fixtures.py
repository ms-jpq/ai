from asyncio import Queue
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from curses import window
from unittest.mock import patch

from ..api.data import Entry
from ..browser import run
from ..browser.state import State
from ..ranger.events import Event, Key


def entry(identifier: int) -> Entry:
    return Entry(
        id=identifier, title="Dog", content="Nap", status="unread", feed_title="Dogs"
    )


@contextmanager
def key_events(*steps: str | None) -> Iterator[None]:
    async def events(screen: window, *, queue: Queue[Event]) -> AsyncIterator[Event]:
        for step in steps:
            if step is None:
                yield await queue.get()
            else:
                for char in step:
                    yield Key(code=ord(char))

    with patch.object(run, "events", new=events):
        yield


@contextmanager
def record_frames() -> Iterator[list[State]]:
    frames: list[State] = []

    def render(
        screen: window,
        *,
        state: State,
        reading_width: int,
        reading_padding: int,
        scrolloff: int,
        column_ratios: tuple[int, int, int],
    ) -> tuple[State, int]:
        frames.append(state)
        return state, 10

    with patch.object(run, "render", new=render):
        yield frames
