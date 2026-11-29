from asyncio import Queue
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from curses import window
from typing import Unpack
from unittest.mock import Mock, patch

from ..api.data import Entry
from ..browser import run
from ..browser.repr import DisplayOptions
from ..browser.state import State
from ..ranger.events import Event, Key

DISPLAY: DisplayOptions = {
    "reading_width": 80,
    "reading_padding": 0,
    "scrolloff": 3,
    "column_ratios": (1, 3, 5),
}


def screen() -> Mock:
    terminal = Mock(spec=window)
    terminal.getmaxyx.return_value = (12, 80)
    return terminal


def entry(identifier: int) -> Entry:
    return Entry(
        id=identifier, title="Dog", content="Nap", status="unread", feed_title="Dogs"
    )


@contextmanager
def key_events(*steps: str | None) -> Iterator[None]:
    async def events(
        screen: window,
        *,
        queue: Queue[Event],
        title: str,
        interval: Callable[[], float | None],
    ) -> AsyncIterator[Event]:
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
        **display: Unpack[DisplayOptions],
    ) -> tuple[State, int]:
        frames.append(state)
        return state, 10

    with patch.object(run, "render", new=render):
        yield frames
