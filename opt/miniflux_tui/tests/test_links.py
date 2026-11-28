from asyncio import Queue, wait_for
from collections.abc import AsyncIterator
from curses import window
from dataclasses import replace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import Mock, patch

from ..api.client import Client
from ..api.data import Category, Entry, Feed, parse_entry
from ..browser import run
from ..browser.state import Folder, Source, State, View
from ..ranger.events import Event, Key


class EntryLinksTests(TestCase):
    def test_parse_links_and_missing_links(self) -> None:
        payload = {
            "id": 1,
            "title": "Dog",
            "content": "Nap",
            "status": "unread",
            "feed": {"title": "Dogs"},
        }
        for links in (
            {},
            {"url": "https://dogs.invalid/article"},
            {"comments_url": "https://dogs.invalid/comments"},
            {
                "url": "https://dogs.invalid/article",
                "comments_url": "https://dogs.invalid/comments",
            },
        ):
            with self.subTest(links=links):
                entry = parse_entry(payload | links)
                self.assertEqual(entry.url, links.get("url", ""))
                self.assertEqual(entry.comments_url, links.get("comments_url", ""))
        for invalid in ({"comments_url": 3}, {"url": None}):
            with self.subTest(invalid=invalid), self.assertRaises(AssertionError):
                parse_entry(payload | invalid)


class LinkKeysTests(IsolatedAsyncioTestCase):
    async def test_link_keys_fallbacks_and_browser_failure(self) -> None:
        article = Entry(
            id=1,
            title="Dog",
            content="Nap",
            status="unread",
            feed_title="Dogs",
            url="https://dogs.invalid/article",
            comments_url="https://dogs.invalid/comments",
        )
        for key, entry, read, reading, result, expected in (
            ("o", article, False, False, True, article.url),
            ("c", article, False, True, True, article.comments_url),
            ("c", replace(article, comments_url=""), False, False, True, article.url),
            (
                "O",
                article,
                False,
                False,
                True,
                "https://reader.invalid/miniflux/unread/entry/1",
            ),
            (
                "O",
                article,
                True,
                True,
                True,
                "https://reader.invalid/miniflux/history/entry/1",
            ),
            (
                "o",
                replace(article, url=""),
                False,
                False,
                True,
                "https://reader.invalid/miniflux/unread/entry/1",
            ),
            (
                "c",
                replace(article, url="", comments_url=""),
                False,
                False,
                True,
                "https://reader.invalid/miniflux/unread/entry/1",
            ),
            ("o", article, False, False, False, article.url),
            ("o", article, False, False, OSError("offline"), article.url),
        ):
            with self.subTest(key=key, entry=entry, result=result):
                folder = Folder(title="Dogs", children=(entry,))
                initial = State(
                    stack=(View(folder=folder, items=(entry,)),),
                    read=frozenset({1}) if read else frozenset(),
                    reading=reading,
                    message="",
                )
                frames: list[State] = []

                async def events(
                    screen: window, *, queue: Queue[Event | None]
                ) -> AsyncIterator[Event | None]:
                    yield await queue.get()
                    yield Key(code=ord(key))
                    yield await queue.get()
                    yield Key(code=ord("q"))

                def render(screen: window, *, state: State) -> tuple[State, int]:
                    frames.append(state)
                    return state, 10

                connection: Client = Mock(
                    spec=Client, url="https://reader.invalid/miniflux/"
                )
                browser = Mock(
                    side_effect=result if isinstance(result, Exception) else None,
                    return_value=result,
                )
                with (
                    patch.object(run, "initialize", return_value=initial),
                    patch.object(run, "events", new=events),
                    patch.object(run, "render", new=render),
                    patch.object(run, "open_new_tab", new=browser),
                ):
                    await wait_for(
                        run._interact(Mock(spec=window), connection=connection),
                        timeout=2,
                    )
                browser.assert_called_once_with(expected)
                self.assertEqual(frames[-1].read, initial.read)
                self.assertEqual(frames[-1].reading, initial.reading)
                self.assertEqual(bool(frames[-1].message), result is not True)

    async def test_link_keys_on_empty_list_do_nothing(self) -> None:
        async def events(
            screen: window, *, queue: Queue[Event | None]
        ) -> AsyncIterator[Event | None]:
            for key in "ocOq":
                yield Key(code=ord(key))

        initial = State()
        with (
            patch.object(run, "initialize", return_value=initial),
            patch.object(run, "events", new=events),
            patch.object(run, "render", return_value=(initial, 10)),
            patch.object(run, "open_new_tab") as browser,
        ):
            await run._interact(Mock(spec=window), connection=Mock(spec=Client))
        browser.assert_not_called()

    async def test_folder_link_keys(self) -> None:
        cases: tuple[tuple[Source | None, str], ...] = (
            (None, "/"),
            ("all", "/feeds"),
            ("unread", "/unread"),
            ("history", "/history"),
            ("categories", "/categories"),
            (Category(id=2, title="Dogs"), "/category/2/feeds"),
            (Feed(id=3, title="Dogs", category_id=2), "/feed/3/entries"),
        )

        async def events(
            screen: window, *, queue: Queue[Event | None]
        ) -> AsyncIterator[Event | None]:
            for key in "ocOq":
                yield Key(code=ord(key))

        for source, resource in cases:
            with self.subTest(source=source):
                folder = Folder(title="Dogs", children=(), source=source)
                root = Folder(title="~", children=(folder,))
                initial = State(stack=(View(folder=root, items=(folder,)),))
                with (
                    patch.object(run, "initialize", return_value=initial),
                    patch.object(run, "events", new=events),
                    patch.object(run, "render", return_value=(initial, 10)),
                    patch.object(run, "open_new_tab", return_value=True) as browser,
                ):
                    await run._interact(
                        Mock(spec=window),
                        connection=Mock(
                            spec=Client, url="https://reader.invalid/miniflux/"
                        ),
                    )
                self.assertEqual(
                    [call.args for call in browser.call_args_list],
                    [("https://reader.invalid/miniflux" + resource,)] * 3,
                )
