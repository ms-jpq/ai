from asyncio import Event, Task, TaskGroup
from functools import partial
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from ..api import endpoints
from ..api.client import Client
from ..api.data import Category, Feed, Status
from ..browser import catalog, paging
from ..browser.catalog import Source
from ..browser.state import State, View
from .fixtures import entry


class FetchTests(IsolatedAsyncioTestCase):
    async def test_hidden_load_is_canceled_and_can_restart_on_return(self) -> None:
        view = View(catalog.folder("all"), items=(), more=True)
        visible = State(stack=(view,))
        loading: dict[object, Task[None]] = {}
        release = Event()

        async def load(view: View) -> None:
            await release.wait()

        async with TaskGroup() as group:
            schedule = partial(
                paging.schedule,
                rows=10,
                loading=loading,
                load=load,
                spawn=group.create_task,
            )
            schedule(visible)
            first = loading[view.token]
            schedule(visible)
            self.assertIs(loading[view.token], first)
            schedule(State())
            self.assertFalse(loading)
            schedule(visible)
            self.assertIsNot(loading[view.token], first)
            release.set()
        self.assertTrue(first.cancelled())

    async def test_catalog_and_folder_routes(self) -> None:
        connection: Client = Mock(spec=Client)
        self.assertEqual(
            catalog.root().children,
            (
                catalog.folder("all"),
                catalog.folder("unread"),
                catalog.folder("history"),
                catalog.folder("categories"),
            ),
        )
        category = Category(id=1, title="Dogs")
        feed = Feed(id=2, title="Dogs", category_id=1)
        with patch.object(
            endpoints, "categories", new=AsyncMock(return_value=(category,))
        ) as categories:
            self.assertEqual(
                await paging.fetch(
                    View(catalog.folder("categories"), items=()),
                    connection=connection,
                    page_size=15,
                ),
                (catalog.folder(category),),
            )
            categories.assert_awaited_once_with(connection)
        with patch.object(
            endpoints, "feeds", new=AsyncMock(return_value=(feed,))
        ) as feeds:
            self.assertEqual(
                await paging.fetch(
                    View(catalog.folder(category), items=()),
                    connection=connection,
                    page_size=15,
                ),
                (catalog.folder(feed),),
            )
            feeds.assert_awaited_once_with(connection, category_id=1)

    async def test_entry_routes(self) -> None:
        connection: Client = Mock(spec=Client)

        cases: tuple[tuple[Source, str, tuple[Status, ...]], ...] = (
            ("all", "/v1/entries", ("unread", "read")),
            ("unread", "/v1/entries", ("unread",)),
            ("history", "/v1/entries", ("read",)),
            (
                Feed(id=2, title="Dogs", category_id=1),
                "/v1/feeds/2/entries",
                ("unread",),
            ),
        )
        for source, resource, statuses in cases:
            with self.subTest(source=source), patch.object(
                endpoints, "entry_page", new=AsyncMock(return_value=(entry(1),))
            ) as fetch:
                self.assertEqual(
                    await paging.fetch(
                        View(catalog.folder(source), items=(entry(2),)),
                        connection=connection,
                        page_size=17,
                    ),
                    (entry(1),),
                )
                fetch.assert_called_once_with(
                    connection,
                    resource=resource,
                    statuses=statuses,
                    limit=17,
                    before_entry_id=2,
                )

    async def test_empty_and_failed_catalog(self) -> None:
        connection: Client = Mock(spec=Client)
        view = View(catalog.folder("categories"), items=())
        with patch.object(endpoints, "categories", new=AsyncMock(return_value=())):
            self.assertEqual(
                await paging.fetch(view, connection=connection, page_size=9), ()
            )
        with patch.object(
            endpoints, "categories", new=AsyncMock(side_effect=OSError("offline"))
        ):
            with self.assertRaisesRegex(OSError, "offline"):
                await paging.fetch(view, connection=connection, page_size=9)
