from collections.abc import AsyncIterator
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from ..api import endpoints
from ..api.client import Client
from ..api.data import Category, Entry, Feed, Status
from ..browser import catalog, paging
from ..browser.catalog import Source
from .fixtures import entry


class FetchTests(IsolatedAsyncioTestCase):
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
                await anext(
                    paging.fetch(catalog.folder("categories"), connection=connection)
                ),
                (catalog.folder(category),),
            )
            categories.assert_awaited_once_with(connection)
        with patch.object(
            endpoints, "feeds", new=AsyncMock(return_value=(feed,))
        ) as feeds:
            self.assertEqual(
                await anext(
                    paging.fetch(catalog.folder(category), connection=connection)
                ),
                (catalog.folder(feed),),
            )
            feeds.assert_awaited_once_with(connection, category_id=1)

    async def test_entry_routes(self) -> None:
        connection: Client = Mock(spec=Client)

        async def entries(
            connection: Client, **kwargs: object
        ) -> AsyncIterator[tuple[Entry, ...]]:
            yield (entry(1),)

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
                endpoints, "entries", side_effect=entries
            ) as fetch:
                self.assertEqual(
                    await anext(
                        paging.fetch(catalog.folder(source), connection=connection)
                    ),
                    (entry(1),),
                )
                fetch.assert_called_once_with(
                    connection,
                    resource=resource,
                    statuses=statuses,
                    limit=paging.BATCH_SIZE,
                )

    async def test_empty_and_failed_catalog(self) -> None:
        connection: Client = Mock(spec=Client)
        folder = catalog.folder("categories")
        with patch.object(endpoints, "categories", new=AsyncMock(return_value=())):
            self.assertEqual(
                await anext(paging.fetch(folder, connection=connection)), ()
            )
        with patch.object(
            endpoints, "categories", new=AsyncMock(side_effect=OSError("offline"))
        ):
            with self.assertRaisesRegex(OSError, "offline"):
                await anext(paging.fetch(folder, connection=connection))
