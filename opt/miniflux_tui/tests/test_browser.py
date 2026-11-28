from asyncio import Event as AsyncEvent
from asyncio import Queue, wait_for
from collections.abc import AsyncIterator
from curses import window
from dataclasses import replace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from ..api import endpoints
from ..api.client import Client
from ..api.data import Category, Entry, Feed
from ..browser import nav, run
from ..browser.run import _fetch
from ..browser.state import (
    BATCH_SIZE,
    Folder,
    State,
    append_page,
    fail_load,
    initialize,
    preview_view,
    refresh_preview,
    selected,
    selection,
    update,
)
from ..ranger.events import Event, Key
from ..ranger.keymap import Action


def _entry(identifier: int) -> Entry:
    return Entry(
        id=identifier, title="Dog", content="Nap", status="unread", feed_title="Dogs"
    )


class NavigationTests(TestCase):
    def test_read_selection_and_back(self) -> None:
        state = initialize(Folder(title="Dogs", children=(_entry(1), _entry(2))))
        state = update(state, action=Action.VISUAL)
        state = update(state, action=Action.DOWN)
        self.assertEqual(tuple(selection(state)), (0, 1))
        state = update(state, action=Action.TOGGLE_READ)
        self.assertEqual(state.read, {1, 2})
        self.assertIsNone(state.anchor)
        state = update(state, action=Action.OPEN)
        self.assertTrue(state.reading)
        state = update(state, action=Action.BACK)
        self.assertFalse(state.reading)
        self.assertEqual(len(state.stack), 1)

    def test_empty_folder_and_cursor_bounds(self) -> None:
        state = initialize(Folder(title="Dogs", children=()))
        for action in (Action.UP, Action.DOWN, Action.BACK, Action.OPEN):
            state = update(state, action=action)
            self.assertEqual(state.stack[-1].cursor, 0)
            self.assertIsNone(selected(state.stack[-1]))
            self.assertFalse(state.reading)

    def test_preview_page_survives_descent(self) -> None:
        folder = Folder(title="Dogs", children=None)
        state = refresh_preview(initialize(Folder(title="~", children=(folder,))))
        preview = preview_view(state)
        assert preview is not None
        items = tuple(_entry(i) for i in range(BATCH_SIZE))
        state = append_page(state, items=items, token=preview.token)
        state = update(state, action=Action.OPEN)
        self.assertEqual(state.stack[-1].items, items)
        self.assertIs(state.stack[-1].token, preview.token)
        self.assertTrue(state.stack[-1].more)
        state = replace(
            state, stack=(*state.stack[:-1], replace(state.stack[-1], cursor=99))
        )
        state = append_page(state, items=(), token=preview.token)
        self.assertFalse(state.stack[-1].more)
        self.assertEqual(state.stack[-1].cursor, BATCH_SIZE - 1)

    def test_failed_and_obsolete_loads(self) -> None:
        state = initialize(Folder(title="Dogs", children=()))
        view = replace(state.stack[-1], more=True, loading=True)
        state = replace(state, stack=(view,))
        self.assertEqual(append_page(state, items=(_entry(1),), token=object()), state)
        state = fail_load(state, token=view.token, message="offline")
        self.assertFalse(state.stack[-1].loading)
        self.assertFalse(state.stack[-1].more)
        self.assertEqual(state.message, "offline")


class FetchTests(IsolatedAsyncioTestCase):
    async def test_animation_repaints_pending_load_and_stops_after_completion(
        self,
    ) -> None:
        for failure in (False, True):
            with self.subTest(failure=failure):
                release = AsyncEvent()
                requests = 0
                frames: list[State] = []

                async def entries(
                    connection: Client, **kwargs: object
                ) -> AsyncIterator[tuple[Entry, ...]]:
                    nonlocal requests
                    requests += 1
                    await release.wait()
                    if failure:
                        raise OSError("offline")
                    yield (_entry(1),)

                async def events(
                    screen: window, *, queue: Queue[Event | None]
                ) -> AsyncIterator[Event | None]:
                    for _ in range(4):
                        yield await queue.get()
                    self.assertEqual(len(frames), 4)
                    self.assertTrue(
                        all(
                            frame.preview is not None and frame.preview.loading
                            for frame in frames
                        )
                    )
                    release.set()
                    yield await queue.get()
                    self.assertIsNotNone(frames[-1].preview)
                    assert frames[-1].preview is not None
                    self.assertFalse(frames[-1].preview.loading)
                    with self.assertRaises(TimeoutError):
                        await wait_for(queue.get(), timeout=0.02)
                    yield Key(code=ord("q"))

                def render(screen: window, *, state: State) -> tuple[State, int]:
                    frames.append(state)
                    return state, 10

                with (
                    patch.object(run, "FRAME_INTERVAL", 0.001),
                    patch.object(run, "events", new=events),
                    patch.object(run, "render", new=render),
                    patch.object(endpoints, "entries", new=entries),
                ):
                    await wait_for(
                        run._interact(Mock(spec=window), connection=Mock(spec=Client)),
                        timeout=2,
                    )
                self.assertEqual(requests, 1)

    async def test_category_feed_and_entry_routes(self) -> None:
        connection: Client = Mock(spec=Client)
        root = nav.catalog()
        assert root.children is not None
        catalog = root.children[-1]
        assert isinstance(catalog, Folder)
        category = Category(id=1, title="Dogs")
        feed = Feed(id=2, title="Dogs", category_id=1)
        with patch.object(
            endpoints, "categories", new=AsyncMock(return_value=(category,))
        ):
            folders = await anext(_fetch(catalog, connection=connection))
        category_folder = folders[0]
        assert isinstance(category_folder, Folder)
        with patch.object(
            endpoints, "feeds", new=AsyncMock(return_value=(feed,))
        ) as feeds:
            folders = await anext(_fetch(category_folder, connection=connection))
            feeds.assert_awaited_once_with(connection, category_id=1)

        async def entries(
            connection: Client, **kwargs: object
        ) -> AsyncIterator[tuple[Entry, ...]]:
            calls.append(kwargs)
            yield (_entry(1),)

        calls: list[dict[str, object]] = []
        with patch.object(endpoints, "entries", new=entries):
            for folder in (*root.children[:3], *folders):
                assert isinstance(folder, Folder)
                self.assertEqual(
                    await anext(_fetch(folder, connection=connection)), (_entry(1),)
                )
        self.assertEqual(
            [call["statuses"] for call in calls],
            [("unread", "read"), ("unread",), ("read",), ("unread",)],
        )
        self.assertEqual(calls[-1]["resource"], "/v1/feeds/2/entries")

    async def test_empty_and_failed_catalog(self) -> None:
        connection: Client = Mock(spec=Client)
        root = nav.catalog()
        assert root.children is not None
        folder = root.children[-1]
        assert isinstance(folder, Folder)
        with patch.object(endpoints, "categories", new=AsyncMock(return_value=())):
            self.assertEqual(await anext(_fetch(folder, connection=connection)), ())
        with patch.object(
            endpoints, "categories", new=AsyncMock(side_effect=OSError("offline"))
        ):
            with self.assertRaisesRegex(OSError, "offline"):
                await anext(_fetch(folder, connection=connection))

    async def test_open_article_saves_and_rolls_back_failed_write(self) -> None:
        async def events(
            screen: window, *, queue: Queue[Event | None]
        ) -> AsyncIterator[Event | None]:
            yield await queue.get()
            yield await queue.get()
            yield Key(code=ord("l"))
            yield Key(code=ord("l"))
            yield await queue.get()
            yield Key(code=ord("q"))

        async def entries(
            connection: Client, **kwargs: object
        ) -> AsyncIterator[tuple[Entry, ...]]:
            yield (_entry(1),)

        def render(screen: window, *, state: State) -> tuple[State, int]:
            frames.append(state)
            return state, 10

        connection: Client = Mock(spec=Client)
        for failure in (None, OSError("offline")):
            with self.subTest(failure=failure):
                frames: list[State] = []
                save = AsyncMock(side_effect=failure)
                with (
                    patch.object(run, "events", new=events),
                    patch.object(run, "render", new=render),
                    patch.object(endpoints, "entries", new=entries),
                    patch.object(endpoints, "update_entries", new=save),
                ):
                    await wait_for(
                        run._interact(Mock(spec=window), connection=connection),
                        timeout=2,
                    )
                save.assert_awaited_once_with(connection, entry_ids=(1,), status="read")
                self.assertTrue(frames[-1].reading)
                self.assertEqual(frames[-1].read, {1} if failure is None else set())
                self.assertEqual(bool(frames[-1].message), failure is not None)
