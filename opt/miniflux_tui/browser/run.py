from asyncio import (
    Lock,
    Queue,
    Task,
    TaskGroup,
    current_task,
    to_thread,
)
from collections.abc import AsyncIterator, Callable, Coroutine, Set
from contextlib import aclosing, suppress
from curses import window
from functools import partial
from http.client import HTTPException
from pathlib import Path
from typing import Any, Unpack
from webbrowser import Error as BrowserError
from webbrowser import open_new_tab

from ..api import endpoints
from ..api.client import Client, connect
from ..ranger.events import Event, Key, Resize, events
from . import bookmark, catalog, nav, paging, spinner
from .keymap import Action, resolve
from .repr import DisplayOptions, measure, page_size, render
from .state import (
    State,
    View,
    initialize,
    refresh_preview,
)

_ERRORS = (AssertionError, OSError, HTTPException, ValueError)


type _Change = Callable[[State], State]


def _spawn[T](
    work: Coroutine[Any, Any, T], *, group: TaskGroup, queue: Queue[Event]
) -> Task[T]:
    task = group.create_task(work)
    task.add_done_callback(lambda _: queue.put_nowait(None))
    return task


def _redraw_interval(loading: dict[object, Task[None]]) -> float | None:
    return (
        spinner.INTERVAL if any(not task.done() for task in loading.values()) else None
    )


async def _load(
    view: View,
    *,
    connection: Client,
    page_size: int,
    lock: Lock,
    pending: Set[int],
    apply: Callable[[_Change], None],
) -> None:
    try:
        async with lock:
            items = await paging.fetch(view, page_size=page_size, connection=connection)
            apply(
                partial(
                    paging.append_page,
                    items=items,
                    token=view.token,
                    pending=pending,
                    page_size=page_size,
                )
            )
    except _ERRORS as error:
        apply(partial(paging.fail_load, token=view.token, message=f"⚠ ↓ {error} | ↻"))


async def _save(
    identifier: int,
    *,
    connection: Client,
    read: bool,
    previous: Task[bool] | None,
    lock: Lock,
    writes: dict[int, Task[bool]],
    apply: Callable[[_Change], None],
) -> bool:
    confirmed = await previous if previous is not None else not read
    try:
        async with lock:
            await endpoints.update_entries(
                connection, entry_ids=(identifier,), status="read" if read else "unread"
            )
            confirmed = read
    except _ERRORS as error:
        statuses = (
            {identifier: confirmed}
            if writes.get(identifier) is current_task()
            else None
        )
        apply(partial(State.update, statuses=statuses, message=f"⚠ ↑ {error}"))
    finally:
        if writes.get(identifier) is current_task():
            del writes[identifier]
    return confirmed


async def _browse(url: str, *, apply: Callable[[_Change], None]) -> None:
    try:
        if not await to_thread(open_new_tab, url):
            raise BrowserError()
    except (BrowserError, OSError, ValueError) as error:
        apply(partial(State.update, message=f"⚠ ↗ {error}"))


async def _commands(
    updates: AsyncIterator[Event],
) -> AsyncIterator[Action | Resize | None]:
    previous = Action.IGNORE
    async for event in updates:
        match event:
            case Key(code=code):
                previous = resolve(code, prefix=previous is Action.PREFIX)
                if previous not in (Action.PREFIX, Action.IGNORE):
                    yield previous
            case _:
                yield event


async def _restore(
    state: State,
    *,
    file: Path | None,
    screen: window,
    connection: Client | None,
    **display: Unpack[DisplayOptions],
) -> tuple[State, bookmark.Bookmark | None, bool]:
    if file is None or connection is None:
        return state, None, True
    saved = None
    try:
        saved = bookmark.read(file)
        if saved is None:
            return state, None, True
        render(screen, state=state.update(message="↩ …"), **display)
        rectangles = measure(
            screen.getmaxyx(),
            state=state.update(reading=saved.reading),
            **display,
        )
        rows, _ = page_size(rectangles)
        state = await bookmark.restore(saved, connection=connection, page_size=rows)
    except _ERRORS as error:
        return state.update(message=f"⚠ ↩ {error}"), saved, False
    return state, saved, True


async def _interact(
    screen: window,
    *,
    connection: Client | None,
    initial_state: State | None = None,
    bookmark_file: Path | None = None,
    **display: Unpack[DisplayOptions],
) -> None:
    paint = partial(render, screen, **display)
    state = initial_state or initialize(catalog.root())
    size = screen.getmaxyx()

    state, saved, can_save = await _restore(
        state, file=bookmark_file, screen=screen, connection=connection, **display
    )

    queue: Queue[Event] = Queue()
    lock = Lock()
    writes: dict[int, Task[bool]] = {}
    loading: dict[object, Task[None]] = {}

    def apply(change: _Change) -> None:
        nonlocal state
        state = change(state)

    load = partial(_load, lock=lock, pending=writes.keys(), apply=apply)
    save = partial(_save, lock=lock, writes=writes, apply=apply)
    rows, _ = page_size(measure(size, state=state, **display))

    queue.put_nowait(None)
    async with (
        TaskGroup() as tg,
        aclosing(
            events(
                screen,
                queue=queue,
                title="Miniflux",
                interval=partial(_redraw_interval, loading),
            )
        ) as updates,
    ):
        spawn = partial(_spawn, group=tg, queue=queue)
        try:
            async for command in _commands(updates):
                match command:
                    case Resize(height=height, width=width):
                        size = height, width
                    case Action.QUIT if not state.reading:
                        break
                    case Action() as action:
                        if connection is None:
                            continue
                        if url := nav.url(
                            state, action=action, base_url=connection.url
                        ):
                            spawn(_browse(url, apply=apply))
                        previous_read = state.read
                        can_save = True
                        state = nav.update(state, action=action, page_size=rows)
                        for identifier in sorted(state.read ^ previous_read):
                            writes[identifier] = spawn(
                                save(
                                    identifier,
                                    connection=connection,
                                    read=identifier in state.read,
                                    previous=writes.get(identifier),
                                ),
                            )

                state = refresh_preview(state)
                rectangles = measure(size, state=state, **display)
                rows, _ = page_size(rectangles)
                if connection is not None:
                    paging.schedule(
                        state,
                        rows=rows,
                        loading=loading,
                        load=partial(load, connection=connection, page_size=rows),
                        spawn=spawn,
                    )
                state, _ = paint(
                    state=state, rectangles=rectangles, loading=frozenset(loading)
                )
                if can_save and bookmark_file is not None:
                    try:
                        saved = bookmark.checkpoint(
                            state, file=bookmark_file, previous=saved
                        )
                    except OSError as error:
                        state = state.update(message=f"⚠ ↩ {error}")
                        bookmark_file = None
        finally:
            if can_save and bookmark_file is not None:
                with suppress(OSError):
                    bookmark.checkpoint(state, file=bookmark_file, previous=saved)
            for task in loading.values():
                task.cancel()


async def interact(
    screen: window,
    *,
    url: str,
    **display: Unpack[DisplayOptions],
) -> None:
    bookmark_file = None
    try:
        with connect(url, timeout=10, retry_base_delay=0.25) as connection:
            bookmark_file = bookmark.path(connection.url)
            await _interact(
                screen, connection=connection, bookmark_file=bookmark_file, **display
            )
    except _ERRORS as error:
        if bookmark_file is not None:
            raise
        await _interact(
            screen,
            connection=None,
            initial_state=State(message=f"⚠ ↔ {error}"),
            **display,
        )
