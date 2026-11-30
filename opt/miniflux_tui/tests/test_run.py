from asyncio import Event as AsyncEvent
from asyncio import Queue, wait_for
from collections.abc import AsyncIterator, Callable
from curses import window
from dataclasses import replace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import ANY, AsyncMock, Mock, patch

from ..api import endpoints
from ..api.client import Client
from ..api.data import Entry
from ..browser import paging
from ..browser import repr as display
from ..browser import run, spinner
from ..browser.catalog import Folder
from ..browser.state import State, initialize
from ..ranger.events import Event, Key, Resize, wait_event
from .fixtures import (
    DISPLAY,
    entry,
    key_events,
    record_frames,
)
from .fixtures import screen as terminal_screen


class RunTests(IsolatedAsyncioTestCase):
    async def test_refresh_reloads_the_open_list_from_the_first_page(self) -> None:
        pages = AsyncMock(side_effect=[(entry(1),), (entry(3), entry(2))])
        with (
            record_frames() as frames,
            key_events(None, None, "lr", None, "q"),
            patch.object(endpoints, "entry_page", new=pages),
        ):
            await wait_for(
                run._interact(
                    terminal_screen(), connection=Mock(spec=Client), **DISPLAY
                ),
                timeout=2,
            )
        self.assertEqual(frames[-1].stack[-1].items, (entry(3), entry(2)))
        first, refreshed = pages.await_args_list
        self.assertEqual(first, refreshed)
        self.assertIsNone(refreshed.kwargs["before_entry_id"])

    async def test_connection_error_repaints_on_resize_and_quits(self) -> None:
        async def updates(*args: object, **kwargs: object) -> AsyncIterator[Event]:
            yield None
            yield Key(code=ord("l"))
            yield Resize(height=18, width=90)
            yield Key(code=ord("q"))
            self.fail("quit did not end the session")

        with (
            patch.object(run, "connect", side_effect=OSError("offline")),
            patch.object(run, "events", side_effect=updates) as events,
            patch.object(paging, "fetch", new_callable=AsyncMock) as fetch,
            patch.object(display, "draw") as draw,
        ):
            await run.interact(terminal_screen(), url="https://dogs.test", **DISPLAY)

        events.assert_called_once()
        fetch.assert_not_awaited()
        self.assertEqual(
            [frame.kwargs["rectangles"][0][1] for frame in draw.call_args_list],
            [80, 90],
        )
        (footer,) = draw.call_args.kwargs["contents"][-1]
        self.assertIn("offline", "".join(text for text, _ in footer))

    async def test_redraw_preserves_a_pending_key_prefix(self) -> None:
        state = initialize(Folder(title="Dogs", children=(entry(1), entry(2))))
        with record_frames() as frames, key_events("jg", None, "gq"):
            await run._interact(
                terminal_screen(),
                connection=Mock(spec=Client),
                initial_state=state,
                **DISPLAY,
            )
        self.assertEqual([frame.stack[-1].cursor for frame in frames], [1, 1, 0])

    async def test_custom_layout_reaches_renderer(self) -> None:
        screen = terminal_screen()
        state = State()
        with (
            patch.object(run, "initialize", return_value=state),
            key_events(None, "q"),
            patch.object(run, "render", return_value=(state, 10)) as render,
        ):
            await run._interact(
                screen,
                connection=Mock(spec=Client),
                reading_width=65,
                reading_padding=3,
                scrolloff=3,
                column_ratios=(2, 3, 4),
            )
        render.assert_called_once_with(
            screen,
            state=state,
            rectangles=ANY,
            loading=frozenset(),
            reading_width=65,
            reading_padding=3,
            scrolloff=3,
            column_ratios=(2, 3, 4),
        )

    async def test_resize_measures_for_paging_and_draws_once(self) -> None:
        async def events(
            screen: window,
            *,
            queue: Queue[Event],
            title: str,
            interval: Callable[[], float | None],
        ) -> AsyncIterator[Event]:
            yield Resize(height=10, width=80)
            yield Resize(height=16, width=80)

        state = replace(
            initialize(Folder(title="Dogs", children=(entry(1),))), reading=True
        )
        options = DISPLAY.copy()
        options["reading_padding"] = 3
        with (
            patch.object(run, "initialize", return_value=state),
            patch.object(run, "events", new=events),
            patch.object(paging, "next_page", return_value=False) as next_page,
            patch.object(display, "draw") as draw,
        ):
            await run._interact(
                terminal_screen(),
                connection=Mock(spec=Client),
                **options,
            )
        self.assertEqual(
            [call.kwargs["page_size"] for call in next_page.call_args_list], [2, 8]
        )
        self.assertEqual(
            [call.kwargs["rectangles"][-2][0] for call in draw.call_args_list], [2, 8]
        )

    async def test_animation_repaints_pending_load_and_stops_after_completion(
        self,
    ) -> None:
        for failure in (False, True):
            with self.subTest(failure=failure):
                release = AsyncEvent()
                requests = 0

                async def entries(
                    connection: Client, **kwargs: object
                ) -> tuple[Entry, ...]:
                    nonlocal requests
                    requests += 1
                    await release.wait()
                    if failure:
                        raise OSError("offline")
                    return (entry(1),)

                async def events(
                    screen: window,
                    *,
                    queue: Queue[Event],
                    title: str,
                    interval: Callable[[], float | None],
                ) -> AsyncIterator[Event]:
                    for _ in range(4):
                        yield await wait_event(queue, interval=interval())
                    self.assertEqual(len(frames), 4)
                    self.assertEqual(interval(), spinner.INTERVAL)
                    release.set()
                    while True:
                        yield await wait_event(queue, interval=interval())
                        if interval() is None and queue.empty():
                            break
                    self.assertIsNone(interval())
                    yield Key(code=ord("q"))

                with (
                    record_frames() as frames,
                    patch.object(spinner, "INTERVAL", 0.001),
                    patch.object(run, "events", new=events),
                    patch.object(endpoints, "entry_page", new=entries),
                ):
                    await wait_for(
                        run._interact(
                            terminal_screen(),
                            connection=Mock(spec=Client),
                            **DISPLAY,
                        ),
                        timeout=2,
                    )
                self.assertEqual(requests, 1)

    async def test_open_article_saves_and_rolls_back_failed_write(self) -> None:
        async def entries(connection: Client, **kwargs: object) -> tuple[Entry, ...]:
            return (entry(1),)

        connection: Client = Mock(spec=Client)
        for failure in (None, OSError("offline")):
            with self.subTest(failure=failure):
                save = AsyncMock(side_effect=failure)
                with (
                    record_frames() as frames,
                    key_events(None, None, "ll", None, "qq"),
                    patch.object(endpoints, "entry_page", new=entries),
                    patch.object(endpoints, "update_entries", new=save),
                ):
                    await wait_for(
                        run._interact(
                            terminal_screen(),
                            connection=connection,
                            **DISPLAY,
                        ),
                        timeout=2,
                    )
                save.assert_awaited_once_with(connection, entry_ids=(1,), status="read")
                self.assertTrue(frames[-2].reading)
                self.assertFalse(frames[-1].reading)
                self.assertEqual(frames[-1].stack, frames[-2].stack)
                self.assertEqual(frames[-1].scroll, frames[-2].scroll)
                self.assertEqual(frames[-1].read, {1} if failure is None else set())
                self.assertEqual(bool(frames[-1].message), failure is not None)
