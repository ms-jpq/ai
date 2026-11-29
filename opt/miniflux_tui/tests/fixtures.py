from collections.abc import Iterator
from contextlib import contextmanager
from curses import window
from unittest.mock import patch

from ..api.data import Entry
from ..browser import run
from ..browser.state import State


def entry(identifier: int) -> Entry:
    return Entry(
        id=identifier, title="Dog", content="Nap", status="unread", feed_title="Dogs"
    )


@contextmanager
def record_frames() -> Iterator[list[State]]:
    frames: list[State] = []

    def render(
        screen: window,
        *,
        state: State,
        reading_width: int,
        column_ratios: tuple[int, int, int],
    ) -> tuple[State, int]:
        frames.append(state)
        return state, 10

    with patch.object(run, "render", new=render):
        yield frames
