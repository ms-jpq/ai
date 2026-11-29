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
from curses import resizeterm, window
from http.client import HTTPException
from pathlib import Path
from webbrowser import Error as BrowserError
from webbrowser import open_new_tab

from ..api import endpoints
from ..api.client import Client, connect
from ..api.data import Entry
from ..ranger.events import Event, Key, Resize, events
from . import bookmark, nav, resume, spinner
from .keymap import BINDINGS, Action, resolve
from .repr import render
from .state import (
    State,
    View,
    append_page,
    cancel_loads,
    fail_load,
    initialize,
    next_page,
    refresh_preview,
    set_message,
    set_read,
    start_load,
    update,
)

_ERRORS = (AssertionError, OSError, HTTPException, ValueError)


async def _interact(
    screen: window,
    *,
    connection: Client,
    reading_width: int,
    column_ratios: tuple[int, int, int],
    bookmark_file: Path | None = None,
) -> None:
    state = initialize(nav.catalog())
    pages: resume.Pages = {}
    last_saved: bookmark.Bookmark | None = None
    resume_failed = False
    if bookmark_file is not None:
        try:
            last_saved = bookmark.read(bookmark_file)
            if last_saved is not None:
                render(
                    screen,
                    state=set_message(state, message="↩ …"),
                    reading_width=reading_width,
                    column_ratios=column_ratios,
                )
                state, pages = await resume.restore(last_saved, connection=connection)
        except _ERRORS as error:
            state = set_message(state, message=f"⚠ ↩ {error}")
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
                state = set_message(state, message=f"⚠ ↩ {error}")
                bookmark_file = None
            else:
                last_saved = saved

    queue: Queue[Event | None] = Queue()
    lock = Lock()
    writes: dict[int, Task[bool]] = {}
    loading: dict[object, Task[None]] = {}

    async def load(view: View) -> None:
        nonlocal state
        try:
            async with lock:
                page = pages.setdefault(
                    view.token, nav.fetch(view.folder, connection=connection)
                )
                items = await anext(page, None) or ()
                statuses = {
                    item.id: item.status == "read"
                    for item in items
                    if isinstance(item, Entry) and item.id not in writes
                }
                state = set_read(state, statuses=statuses)
                state = append_page(state, items=items, token=view.token)
        except _ERRORS as error:
            state = fail_load(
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
            state = set_message(state, message=f"⚠ ↑ {error}")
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
            state = set_message(state, message=f"⚠ ↗ {error}")
        finally:
            queue.put_nowait(None)

    rows = 1
    prefix = False
    repaint: TimerHandle | None = None
    loop = get_running_loop()
    queue.put_nowait(None)
    async with TaskGroup() as tg, aclosing(events(screen, queue=queue)) as updates:
        try:
            async for event in updates:
                match event:
                    case Resize(height=height, width=width):
                        resizeterm(height, width)
                        state, rows = render(
                            screen,
                            state=state,
                            reading_width=reading_width,
                            column_ratios=column_ratios,
                        )
                    case Key(code=code):
                        action, prefix = resolve(code, prefix=prefix)
                        match action:
                            case None:
                                continue
                            case Action.QUIT:
                                break
                            case (
                                Action.OPEN_LINK
                                | Action.OPEN_MINIFLUX
                                | Action.OPEN_COMMENTS
                            ):
                                if (
                                    url := nav.url(
                                        state, action=action, base_url=connection.url
                                    )
                                ) is not None:
                                    tg.create_task(browse(url))
                        previous = state
                        resume_failed = False
                        state = update(state, action=action, page_size=rows)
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
                visible = {
                    view.token: view
                    for view in (state.stack[-1], state.preview)
                    if view is not None
                }
                hidden = loading.keys() - visible.keys()
                for token in hidden:
                    loading.pop(token).cancel()
                    pages.pop(token, None)
                if hidden:
                    state = cancel_loads(state, tokens=hidden)
                for view in visible.values():
                    if (
                        view.folder.source is not None
                        and not state.reading
                        and next_page(view, page_size=rows)
                    ):
                        state = start_load(state, view=view)
                        loading[view.token] = tg.create_task(load(view))
                state, rows = render(
                    screen,
                    state=state,
                    reading_width=reading_width,
                    column_ratios=column_ratios,
                )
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
    screen: window, *, url: str, reading_width: int, column_ratios: tuple[int, int, int]
) -> None:
    try:
        with connect(url) as connection:
            await _interact(
                screen,
                connection=connection,
                reading_width=reading_width,
                column_ratios=column_ratios,
                bookmark_file=bookmark.path(connection.url),
            )
    except _ERRORS as error:
        state = set_message(State(), message=f"⚠ ↔ {error}")
        queue: Queue[Event | None] = Queue()
        async with aclosing(events(screen, queue=queue)) as updates:
            render(
                screen,
                state=state,
                reading_width=reading_width,
                column_ratios=column_ratios,
            )
            async for event in updates:
                match event:
                    case Resize(height=height, width=width):
                        resizeterm(height, width)
                    case Key(code=code) if BINDINGS.get(code) == Action.QUIT:
                        break
                render(
                    screen,
                    state=state,
                    reading_width=reading_width,
                    column_ratios=column_ratios,
                )
