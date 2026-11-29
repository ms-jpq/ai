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
from ..browser import bookmark, catalog, paging, run
from ..browser.bookmark import Bookmark, Location
from ..browser.catalog import Item
from ..browser.state import State, View, selected
from .fixtures import DISPLAY, entry, key_events, record_frames, screen


def _saved(identifier: int, *, source: str = "all") -> Bookmark:
    return Bookmark(
        locations=(
            Location(target=source, cursor=0, offset=0),
            Location(target=f"entry/{identifier}", cursor=14, offset=10),
        ),
        reading=True,
        scroll=7,
    )


class ResumeTests(IsolatedAsyncioTestCase):
    async def test_interaction_saves_and_restores_position(self) -> None:
        async def fetch(
            view: View, *, connection: Client, page_size: int
        ) -> tuple[Entry, ...]:
            return ()

        with TemporaryDirectory() as directory:
            file = Path(directory) / "bookmark.json"
            file.write_text("{")
            with (
                record_frames() as frames,
                patch.object(paging, "fetch", new=fetch),
            ):
                with key_events("jjq"):
                    await run._interact(
                        screen(),
                        connection=Mock(spec=Client),
                        bookmark_file=file,
                        **DISPLAY,
                    )
                saved = bookmark.read(file)
                assert saved is not None
                (location,) = saved.locations
                self.assertEqual(location.target, "history")
                with key_events(None, "q"):
                    await run._interact(
                        screen(),
                        connection=Mock(spec=Client),
                        bookmark_file=file,
                        **DISPLAY,
                    )
                self.assertEqual(
                    selected(frames[-1].stack[-1]), catalog.folder("history")
                )
                self.assertEqual(bookmark.read(file), saved)

    async def test_failed_checkpoint_reports_error_and_stops_writing(self) -> None:
        with (
            TemporaryDirectory() as directory,
            record_frames() as frames,
            key_events(None, "jq"),
            patch.object(bookmark, "write", side_effect=OSError("disk full")) as write,
        ):
            await run._interact(
                screen(),
                connection=Mock(spec=Client),
                bookmark_file=Path(directory) / "bookmark.json",
                **DISPLAY,
            )
        write.assert_called_once()
        self.assertIn("disk full", frames[-1].message)

    async def test_failed_restore_does_not_overwrite_saved_position(self) -> None:
        with TemporaryDirectory() as directory:
            file = Path(directory) / "bookmark.json"
            saved = _saved(16)
            bookmark.write(file, bookmark=saved)
            with (
                patch.object(
                    bookmark, "restore", new=AsyncMock(side_effect=OSError("offline"))
                ),
                key_events("q"),
                patch.object(run, "render", return_value=(State(), 10)),
            ):
                await run._interact(
                    screen(),
                    connection=Mock(spec=Client),
                    bookmark_file=file,
                    **DISPLAY,
                )
            self.assertEqual(bookmark.read(file), saved)

    async def test_resume_continues_at_last_entry_after_resize(self) -> None:
        requests = AsyncMock(
            side_effect=[
                tuple(entry(i) for i in range(30, 20, -1)),
                tuple(entry(i) for i in range(20, 10, -1)),
                tuple(entry(i) for i in range(10, 5, -1)),
            ]
        )
        with (
            patch.object(endpoints, "entry_page", requests),
            patch.object(endpoints, "entry") as direct,
        ):
            state = await bookmark.restore(
                _saved(16), connection=Mock(spec=Client), page_size=10
            )
            next_batch = await paging.fetch(
                state.stack[-1], connection=Mock(spec=Client), page_size=5
            )
        direct.assert_not_called()
        view = state.stack[-1]
        self.assertEqual(selected(view), entry(16))
        self.assertEqual(view.cursor, 14)
        self.assertEqual(view.offset, 10)
        self.assertTrue(state.reading)
        self.assertEqual(state.scroll, 7)
        self.assertEqual(next_batch, tuple(entry(i) for i in range(10, 5, -1)))
        self.assertEqual(
            [
                (call.kwargs["limit"], call.kwargs["before_entry_id"])
                for call in requests.await_args_list
            ],
            [(10, None), (10, 21), (5, 11)],
        )

    async def test_read_article_missing_from_unread_list_is_restored(self) -> None:
        async def fetch(
            view: View, *, connection: Client, page_size: int
        ) -> tuple[Entry, ...]:
            return tuple(entry(i) for i in (20, 19, 17, 16, 15, 14, 13, 12, 11, 10))

        restored_entry = replace(entry(18), status="read")
        with (
            patch.object(paging, "fetch", new=fetch),
            patch.object(
                endpoints, "entry", new=AsyncMock(return_value=restored_entry)
            ) as direct,
        ):
            state = await bookmark.restore(
                _saved(18, source="unread"), connection=Mock(spec=Client), page_size=10
            )
        self.assertEqual(selected(state.stack[-1]), restored_entry)
        self.assertIn(18, state.read)
        self.assertTrue(state.reading)
        self.assertEqual(direct.await_count, 1)

    async def test_deleted_article_falls_back_but_network_errors_propagate(
        self,
    ) -> None:
        async def fetch(
            view: View, *, connection: Client, page_size: int
        ) -> tuple[Entry, ...]:
            return (entry(20),)

        for failure in (
            HTTPError("", 404, "missing", HTTPMessage(), None),
            OSError("offline"),
        ):
            with (
                self.subTest(failure=failure),
                patch.object(paging, "fetch", new=fetch),
                patch.object(endpoints, "entry", new=AsyncMock(side_effect=failure)),
            ):
                if isinstance(failure, HTTPError):
                    state = await bookmark.restore(
                        _saved(18), connection=Mock(spec=Client), page_size=10
                    )
                    self.assertFalse(state.reading)
                    self.assertEqual(state.scroll, 0)
                    self.assertEqual(selected(state.stack[-1]), entry(20))
                    self.assertIn("unavailable", state.message)
                else:
                    with self.assertRaisesRegex(OSError, "offline"):
                        await bookmark.restore(
                            _saved(18), connection=Mock(spec=Client), page_size=10
                        )

    async def test_nested_folder_path_matches_ids_after_title_changes(self) -> None:
        old_category = Category(id=1, title="Old")
        old_feed = Feed(id=2, title="Old", category_id=1)
        category = replace(old_category, title="Dogs")
        feed = replace(old_feed, title="Walks")
        saved = Bookmark(
            locations=(
                Location(target="categories", cursor=3, offset=0),
                Location(target="category/1", cursor=0, offset=0),
                Location(target="feed/2", cursor=0, offset=0),
                Location(target="entry/4", cursor=0, offset=0),
            ),
            reading=False,
            scroll=0,
        )

        async def fetch(
            view: View, *, connection: Client, page_size: int
        ) -> tuple[Item, ...]:
            match view.folder.source:
                case "categories":
                    return (catalog.folder(category),)
                case Category():
                    return (catalog.folder(feed),)
                case Feed():
                    return (entry(4),)
                case _:
                    assert False, view.folder

        with patch.object(paging, "fetch", new=fetch):
            state = await bookmark.restore(
                saved, connection=Mock(spec=Client), page_size=10
            )
        self.assertEqual(len(state.stack), 4)
        self.assertEqual(state.stack[-1].folder.title, "Walks")
        self.assertEqual(selected(state.stack[-1]), entry(4))

    async def test_root_resume_needs_no_requests(self) -> None:
        saved = Bookmark(
            locations=(Location(target="history", cursor=2, offset=0),),
            reading=False,
            scroll=0,
        )
        with patch.object(paging, "fetch") as fetch:
            state = await bookmark.restore(
                saved, connection=Mock(spec=Client), page_size=10
            )
        fetch.assert_not_called()
        self.assertEqual(selected(state.stack[-1]), catalog.folder("history"))
