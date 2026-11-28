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
from collections.abc import AsyncIterator
from contextlib import aclosing
from curses import resizeterm, window
from http.client import HTTPException
from webbrowser import Error as BrowserError
from webbrowser import open_new_tab

from ..api import endpoints
from ..api.client import Client, connect
from ..api.data import Category, Entry, Feed
from ..ranger.events import Event, Key, Resize, events
from ..ranger.keymap import BINDINGS, Action, resolve
from . import nav
from .repr import FRAME_INTERVAL, render
from .state import (
    BATCH_SIZE,
    Folder,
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


async def _fetch(
    folder: Folder, *, connection: Client
) -> AsyncIterator[tuple[Folder | Entry, ...]]:
    source = folder.source
    assert source is not None
    nodes: tuple[Category, ...] | tuple[Feed, ...]

    match source:
        case "categories":
            nodes = await endpoints.categories(connection)
        case Category(id=category_id):
            nodes = await endpoints.feeds(connection, category_id=category_id)
        case _:
            resource = (
                f"/v1/feeds/{source.id}/entries"
                if isinstance(source, Feed)
                else "/v1/entries"
            )
            async for items in endpoints.entries(
                connection,
                resource=resource,
                statuses=(
                    ("unread", "read")
                    if source == "all"
                    else ("read",) if source == "history" else ("unread",)
                ),
                limit=BATCH_SIZE,
            ):
                yield items
            return

    yield tuple(map(nav.folder, nodes))


async def _interact(screen: window, *, connection: Client) -> None:
    state = initialize(nav.catalog())
    queue: Queue[Event | None] = Queue()
    lock = Lock()
    writes: dict[int, Task[bool]] = {}
    pages: dict[object, AsyncIterator[tuple[Folder | Entry, ...]]] = {}
    loading: dict[object, Task[None]] = {}

    async def load(view: View) -> None:
        nonlocal state
        try:
            async with lock:
                page = pages.setdefault(
                    view.token, _fetch(view.folder, connection=connection)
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
                        state, rows = render(screen, state=state)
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
                state, rows = render(screen, state=state)
                if repaint is not None:
                    repaint.cancel()
                    repaint = None
                if any(not task.done() for task in loading.values()):
                    repaint = loop.call_later(FRAME_INTERVAL, queue.put_nowait, None)
        finally:
            if repaint is not None:
                repaint.cancel()
            for task in loading.values():
                task.cancel()


async def interact(screen: window, *, url: str) -> None:
    try:
        with connect(url) as connection:
            await _interact(screen, connection=connection)
    except _ERRORS as error:
        state = set_message(State(), message=f"⚠ ↔ {error}")
        queue: Queue[Event | None] = Queue()
        async with aclosing(events(screen, queue=queue)) as updates:
            render(screen, state=state)
            async for event in updates:
                match event:
                    case Resize(height=height, width=width):
                        resizeterm(height, width)
                    case Key(code=code) if BINDINGS.get(code) == Action.QUIT:
                        break
                render(screen, state=state)
