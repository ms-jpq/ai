import curses
from asyncio import Queue, get_running_loop, timeout
from collections.abc import AsyncGenerator, Callable
from contextlib import ExitStack, suppress
from curses import (
    BUTTON4_PRESSED,
    BUTTON5_PRESSED,
    KEY_DOWN,
    KEY_UP,
    error,
    getmouse,
    mousemask,
    resizeterm,
    window,
)
from dataclasses import dataclass
from os import get_terminal_size
from signal import Signals, getsignal, signal
from sys import stderr, stdin


@dataclass(frozen=True, slots=True)
class Key:
    code: int


@dataclass(frozen=True, slots=True)
class Resize:
    height: int
    width: int


type Event = Key | Resize | None


def _write_title(title: str) -> None:
    if stderr.isatty():
        stderr.write(f"\x1b]2;{title}\x1b\\")
        stderr.flush()


async def wait_event(queue: Queue[Event], *, interval: float | None) -> Event:
    with suppress(TimeoutError):
        async with timeout(interval):
            return await queue.get()
    return None


async def events(
    screen: window,
    *,
    queue: Queue[Event],
    title: str,
    interval: Callable[[], float | None],
) -> AsyncGenerator[Event]:
    fd = stdin.fileno()

    def on_input() -> None:
        while (key := screen.getch()) != -1:
            match key:
                case curses.KEY_MOUSE:
                    with suppress(error):
                        _, _, _, _, buttons = getmouse()
                        if buttons & BUTTON4_PRESSED:
                            queue.put_nowait(Key(code=KEY_UP))
                        elif buttons & BUTTON5_PRESSED:
                            queue.put_nowait(Key(code=KEY_DOWN))
                case curses.KEY_RESIZE:
                    continue
                case _:
                    queue.put_nowait(Key(code=key))

    def on_resize() -> None:
        cols, lines = get_terminal_size(fd)
        queue.put_nowait(Resize(height=lines, width=cols))

    loop = get_running_loop()
    with ExitStack() as es:
        _write_title(title)
        es.callback(_write_title, "")

        _, previous_mask = mousemask(BUTTON4_PRESSED | BUTTON5_PRESSED)
        es.callback(mousemask, previous_mask)

        previous_handler = getsignal(Signals.SIGWINCH)
        es.callback(signal, Signals.SIGWINCH, previous_handler)

        loop.add_signal_handler(Signals.SIGWINCH, on_resize)
        es.callback(loop.remove_signal_handler, Signals.SIGWINCH)

        loop.add_reader(fd, on_input)
        es.callback(loop.remove_reader, fd)

        on_resize()
        on_input()
        while True:
            event = await wait_event(queue, interval=interval())
            if isinstance(event, Resize):
                resizeterm(event.height, event.width)
            yield event
