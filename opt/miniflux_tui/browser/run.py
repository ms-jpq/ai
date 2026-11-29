from asyncio import (
    Lock,
    Queue,
    Task,
    TaskGroup,
    TimerHandle,
    current_task,
    get_running_loop,
    to_thread,
)
from contextlib import aclosing
from curses import window
from dataclasses import replace
from functools import partial
from http.client import HTTPException
from pathlib import Path
from typing import Unpack
from webbrowser import Error as BrowserError
from webbrowser import open_new_tab

from ..api import endpoints
from ..api.client import Client, connect
from ..ranger.events import Event, Key, Resize, events
from . import bookmark, catalog, nav, paging, resume, spinner
from .keymap import BINDINGS, Action, resolve
from .repr import DisplayOptions, measure, page_size, render
from .state import (
    State,
    View,
    apply_entry_statuses,
    initialize,
    refresh_preview,
    set_read,
)

_ERRORS = (AssertionError, OSError, HTTPException, ValueError)


async def _interact(
    screen: window,
    *,
    connection: Client,
    bookmark_file: Path | None = None,
    **display: Unpack[DisplayOptions],
) -> None:
    paint = partial(render, screen, **display)
    state = initialize(catalog.root())
    size = screen.getmaxyx()

    last_saved: bookmark.Bookmark | None = None
    resume_failed = False
    if bookmark_file is not None:
        try:
            last_saved = bookmark.read(bookmark_file)
            if last_saved is not None:
                paint(state=replace(state, message="↩ …"))
                rows, _ = page_size(
                    measure(
                        size,
                        state=replace(state, reading=last_saved.reading),
                        **display,
                    )
                )
                state = await resume.restore(
                    last_saved, connection=connection, page_size=rows
                )
        except _ERRORS as error:
            state = replace(state, message=f"⚠ ↩ {error}")
            resume_failed = True

    def checkpoint() -> None:
        nonlocal state, last_saved, bookmark_file
        if bookmark_file is None or resume_failed:
            return
        saved = bookmark.capture(state)
        if saved != last_saved:
            try:
                bookmark.write(bookmark_file, bookmark=saved)
            except OSError as error:
                state = replace(state, message=f"⚠ ↩ {error}")
                bookmark_file = None
            else:
                last_saved = saved

    queue: Queue[Event] = Queue()
    lock = Lock()
    writes: dict[int, Task[bool]] = {}
    loading: dict[object, Task[None]] = {}

    async def load(view: View, *, page_size: int) -> None:
        nonlocal state
        try:
            async with lock:
                items = await paging.fetch(
                    view, page_size=page_size, connection=connection
                )
                state = apply_entry_statuses(state, items=items, pending=writes.keys())
                state = paging.append_page(
                    state, items=items, token=view.token, page_size=page_size
                )
        except _ERRORS as error:
            state = paging.fail_load(
                state,
                token=view.token,
                message=f"⚠ ↓ {error} | ↻",
            )
        finally:
            queue.put_nowait(None)

    async def save(
        identifier: int, *, read: bool, confirmed: bool, previous: Task[bool] | None
    ) -> bool:
        nonlocal state
        if previous is not None:
            confirmed = await previous
        try:
            async with lock:
                await endpoints.update_entries(
                    connection,
                    entry_ids=(identifier,),
                    status="read" if read else "unread",
                )
                confirmed = read
        except _ERRORS as error:
            if writes.get(identifier) is current_task():
                state = set_read(state, statuses={identifier: confirmed})
            state = replace(state, message=f"⚠ ↑ {error}")
        finally:
            if writes.get(identifier) is current_task():
                del writes[identifier]
            queue.put_nowait(None)
        return confirmed

    async def browse(url: str) -> None:
        nonlocal state
        try:
            if not await to_thread(open_new_tab, url):
                raise BrowserError()
        except (BrowserError, OSError, ValueError) as error:
            state = replace(state, message=f"⚠ ↗ {error}")
        finally:
            queue.put_nowait(None)

    rows, _ = page_size(measure(size, state=state, **display))
    action = Action.IGNORE
    repaint: TimerHandle | None = None
    loop = get_running_loop()
    queue.put_nowait(None)
    async with TaskGroup() as tg, aclosing(events(screen, queue=queue)) as updates:
        try:
            async for event in updates:
                match event:
                    case Resize(height=height, width=width):
                        size = height, width
                    case Key(code=code):
                        action = resolve(code, prefix=action is Action.PREFIX)
                        match action:
                            case Action.PREFIX | Action.IGNORE:
                                continue
                            case Action.QUIT if not state.reading:
                                break
                            case (
                                Action.OPEN_LINK
                                | Action.OPEN_MINIFLUX
                                | Action.OPEN_COMMENTS
                            ):
                                if url := nav.url(
                                    state, action=action, base_url=connection.url
                                ):
                                    tg.create_task(browse(url))
                        previous = state
                        resume_failed = False
                        state = nav.update(state, action=action, page_size=rows)
                        for identifier in sorted(state.read ^ previous.read):
                            writes[identifier] = tg.create_task(
                                save(
                                    identifier,
                                    read=identifier in state.read,
                                    confirmed=identifier in previous.read,
                                    previous=writes.get(identifier),
                                )
                            )

                state = refresh_preview(state)
                rectangles = measure(size, state=state, **display)
                rows, _ = page_size(rectangles)
                visible = {
                    view.token: view
                    for view in (state.stack[-1], state.preview)
                    if view is not None
                }
                hidden = loading.keys() - visible.keys()
                for token in hidden:
                    loading.pop(token).cancel()
                if hidden:
                    state = paging.cancel_loads(state, tokens=hidden)
                for view in visible.values():
                    if (
                        not state.reading or view is state.stack[-1]
                    ) and paging.next_page(view, page_size=rows):
                        state = paging.start_load(state, view=view)
                        loading[view.token] = tg.create_task(load(view, page_size=rows))
                state, rows = paint(state=state, rectangles=rectangles)
                checkpoint()
                if repaint is not None:
                    repaint.cancel()
                    repaint = None
                if any(not task.done() for task in loading.values()):
                    repaint = loop.call_later(spinner.INTERVAL, queue.put_nowait, None)
        finally:
            checkpoint()
            if repaint is not None:
                repaint.cancel()
            for task in loading.values():
                task.cancel()


async def interact(
    screen: window,
    *,
    url: str,
    **display: Unpack[DisplayOptions],
) -> None:
    try:
        with connect(url) as connection:
            await _interact(
                screen,
                connection=connection,
                bookmark_file=bookmark.path(connection.url),
                **display,
            )
    except _ERRORS as error:
        state = State(message=f"⚠ ↔ {error}")
        screen.redrawwin()
        queue: Queue[Event] = Queue()
        async with aclosing(events(screen, queue=queue)) as updates:
            paint = partial(render, screen, state=state, **display)
            paint()
            async for event in updates:
                match event:
                    case Key(code=code) if BINDINGS.get(code) == Action.QUIT:
                        break
                paint()
