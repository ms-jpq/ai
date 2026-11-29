from asyncio import Queue
from collections.abc import AsyncIterator
from curses import window
from dataclasses import replace
from http.client import HTTPMessage
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch
from urllib.error import HTTPError

from ..api import endpoints
from ..api.client import Client
from ..api.data import Category, Entry, Feed
from ..browser import bookmark, nav, resume, run
from ..browser.bookmark import Bookmark, Location
from ..browser.state import Folder, Source, State, selected
from ..ranger.events import Event, Key
from .fixtures import entry, record_frames


def _saved(identifier: int, *, source: Source = "all") -> Bookmark:
    return Bookmark(
        locations=(
            Location(source=None, target=source, cursor=0, offset=0),
            Location(source=source, target=identifier, cursor=14, offset=10),
        ),
        reading=True,
        scroll=7,
    )


class ResumeTests(IsolatedAsyncioTestCase):
    async def test_interaction_saves_and_restores_position(self) -> None:
        async def fetch(
            node: Folder, *, connection: Client
        ) -> AsyncIterator[tuple[Entry, ...]]:
            yield ()

        async def move(
            screen: window, *, queue: Queue[Event | None]
        ) -> AsyncIterator[Event | None]:
            for key in "jjq":
                yield Key(code=ord(key))

        async def reopen(
            screen: window, *, queue: Queue[Event | None]
        ) -> AsyncIterator[Event | None]:
            yield await queue.get()
            yield Key(code=ord("q"))

        with TemporaryDirectory() as directory:
            file = Path(directory) / "bookmark.json"
            with (
                record_frames() as frames,
                patch.object(nav, "fetch", new=fetch),
            ):
                with patch.object(run, "events", new=move):
                    await run._interact(
                        Mock(spec=window),
                        connection=Mock(spec=Client),
                        bookmark_file=file,
                        reading_width=80,
                        column_ratios=(1, 3, 5),
                    )
                saved = bookmark.read(file)
                assert saved is not None
                (location,) = saved.locations
                self.assertEqual(location.target, "history")
                with patch.object(run, "events", new=reopen):
                    await run._interact(
                        Mock(spec=window),
                        connection=Mock(spec=Client),
                        bookmark_file=file,
                        reading_width=80,
                        column_ratios=(1, 3, 5),
                    )
                self.assertEqual(selected(frames[-1].stack[-1]), nav.folder("history"))
                self.assertEqual(bookmark.read(file), saved)

    async def test_failed_restore_does_not_overwrite_saved_position(self) -> None:
        async def events(
            screen: window, *, queue: Queue[Event | None]
        ) -> AsyncIterator[Event | None]:
            yield Key(code=ord("q"))

        with TemporaryDirectory() as directory:
            file = Path(directory) / "bookmark.json"
            saved = _saved(16)
            bookmark.write(file, bookmark=saved)
            with (
                patch.object(
                    resume, "restore", new=AsyncMock(side_effect=OSError("offline"))
                ),
                patch.object(run, "events", new=events),
                patch.object(run, "render", return_value=(State(), 10)),
            ):
                await run._interact(
                    Mock(spec=window),
                    connection=Mock(spec=Client),
                    bookmark_file=file,
                    reading_width=80,
                    column_ratios=(1, 3, 5),
                )
            self.assertEqual(bookmark.read(file), saved)

    async def test_entry_identity_and_page_iterator_survive_resume(self) -> None:
        async def fetch(
            node: Folder, *, connection: Client
        ) -> AsyncIterator[tuple[Entry, ...]]:
            for start in (30, 20, 10):
                yield tuple(
                    entry(identifier) for identifier in range(start, start - 10, -1)
                )

        with (
            patch.object(nav, "fetch", new=fetch),
            patch.object(endpoints, "entry") as direct,
        ):
            state, pages = await resume.restore(
                _saved(16), connection=Mock(spec=Client)
            )
        direct.assert_not_called()
        view = state.stack[-1]
        self.assertEqual(selected(view), entry(16))
        self.assertEqual(view.cursor, 14)
        self.assertEqual(view.offset, 10)
        self.assertTrue(state.reading)
        self.assertEqual(state.scroll, 7)
        self.assertEqual(
            await anext(pages[view.token]), tuple(entry(i) for i in range(10, 0, -1))
        )

    async def test_read_article_missing_from_unread_list_is_restored(self) -> None:
        async def fetch(
            node: Folder, *, connection: Client
        ) -> AsyncIterator[tuple[Entry, ...]]:
            yield tuple(entry(i) for i in (20, 19, 17, 16, 15, 14, 13, 12, 11, 10))

        restored_entry = replace(entry(18), status="read")
        with (
            patch.object(nav, "fetch", new=fetch),
            patch.object(
                endpoints, "entry", new=AsyncMock(return_value=restored_entry)
            ) as direct,
        ):
            state, _ = await resume.restore(
                _saved(18, source="unread"), connection=Mock(spec=Client)
            )
        self.assertEqual(selected(state.stack[-1]), restored_entry)
        self.assertIn(18, state.read)
        self.assertTrue(state.reading)
        self.assertEqual(direct.await_count, 1)

    async def test_deleted_article_falls_back_but_network_errors_propagate(
        self,
    ) -> None:
        async def fetch(
            node: Folder, *, connection: Client
        ) -> AsyncIterator[tuple[Entry, ...]]:
            yield (entry(20),)

        for failure in (
            HTTPError("", 404, "missing", HTTPMessage(), None),
            OSError("offline"),
        ):
            with (
                self.subTest(failure=failure),
                patch.object(nav, "fetch", new=fetch),
                patch.object(endpoints, "entry", new=AsyncMock(side_effect=failure)),
            ):
                if isinstance(failure, HTTPError):
                    state, _ = await resume.restore(
                        _saved(18), connection=Mock(spec=Client)
                    )
                    self.assertFalse(state.reading)
                    self.assertEqual(state.scroll, 0)
                    self.assertEqual(selected(state.stack[-1]), entry(20))
                    self.assertIn("unavailable", state.message)
                else:
                    with self.assertRaisesRegex(OSError, "offline"):
                        await resume.restore(_saved(18), connection=Mock(spec=Client))

    async def test_nested_folder_path_matches_ids_after_title_changes(self) -> None:
        old_category = Category(id=1, title="Old")
        old_feed = Feed(id=2, title="Old", category_id=1)
        category = replace(old_category, title="Dogs")
        feed = replace(old_feed, title="Walks")
        saved = Bookmark(
            locations=(
                Location(source=None, target="categories", cursor=3, offset=0),
                Location(source="categories", target=old_category, cursor=0, offset=0),
                Location(source=old_category, target=old_feed, cursor=0, offset=0),
                Location(source=old_feed, target=4, cursor=0, offset=0),
            ),
            reading=False,
            scroll=0,
        )

        async def fetch(
            node: Folder, *, connection: Client
        ) -> AsyncIterator[tuple[Folder | Entry, ...]]:
            match node.source:
                case "categories":
                    yield (nav.folder(category),)
                case Category():
                    yield (nav.folder(feed),)
                case Feed():
                    yield (entry(4),)

        with patch.object(nav, "fetch", new=fetch):
            state, _ = await resume.restore(saved, connection=Mock(spec=Client))
        self.assertEqual(len(state.stack), 4)
        self.assertEqual(state.stack[-1].folder.title, "Walks")
        self.assertEqual(selected(state.stack[-1]), entry(4))

    async def test_root_resume_needs_no_requests(self) -> None:
        saved = Bookmark(
            locations=(Location(source=None, target="history", cursor=2, offset=0),),
            reading=False,
            scroll=0,
        )
        with patch.object(nav, "fetch") as fetch:
            state, pages = await resume.restore(saved, connection=Mock(spec=Client))
        fetch.assert_not_called()
        self.assertEqual(selected(state.stack[-1]), nav.folder("history"))
        self.assertEqual(pages, {})
