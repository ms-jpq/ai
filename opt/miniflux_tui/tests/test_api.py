from functools import partial
from http import HTTPMethod
from http.client import HTTPMessage
from io import BytesIO
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import OpenerDirector

from ..api import endpoints
from ..api.client import Client, request
from ..api.data import Entry


class ApiTests(IsolatedAsyncioTestCase):
    async def test_catalog_endpoints_require_arrays_of_valid_records(self) -> None:
        invalid: tuple[object, ...] = ({}, [{}])
        for fetch in (endpoints.categories, partial(endpoints.feeds, category_id=None)):
            for payload in invalid:
                with (
                    self.subTest(endpoint=fetch, payload=payload),
                    patch.object(
                        endpoints, "request", new=AsyncMock(return_value=payload)
                    ),
                    self.assertRaises(AssertionError),
                ):
                    await fetch(Mock())

    async def test_fetch_entry_preserves_read_status_and_links(self) -> None:
        client = Mock()
        payload = {
            "id": 7,
            "title": "Dog",
            "content": "Nap",
            "status": "read",
            "feed": {"title": "Dogs"},
            "url": "https://dogs.invalid/article",
            "comments_url": "https://dogs.invalid/comments",
        }
        with patch.object(
            endpoints, "request", AsyncMock(return_value=payload)
        ) as fetch:
            actual = await endpoints.entry(client, entry_id=7)
        self.assertEqual(
            actual,
            Entry(
                id=7,
                title="Dog",
                content="Nap",
                status="read",
                feed_title="Dogs",
                url="https://dogs.invalid/article",
                comments_url="https://dogs.invalid/comments",
            ),
        )
        fetch.assert_awaited_once_with(client, resource="/v1/entries/7")

    async def test_fetch_entry_rejects_invalid_response_and_propagates_failure(
        self,
    ) -> None:
        with (
            patch.object(endpoints, "request", AsyncMock(return_value={})),
            self.assertRaises(AssertionError),
        ):
            await endpoints.entry(Mock(), entry_id=7)
        error = HTTPError("", 404, "missing", HTTPMessage(), None)
        with (
            patch.object(endpoints, "request", AsyncMock(side_effect=error)),
            self.assertRaises(HTTPError) as raised,
        ):
            await endpoints.entry(Mock(), entry_id=7)
        self.assertIs(raised.exception, error)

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
                entry = Entry.parse(payload | links)
                self.assertEqual(entry.url, links.get("url", ""))
                self.assertEqual(entry.comments_url, links.get("comments_url", ""))
        for invalid in ({"comments_url": 3}, {"url": None}):
            with self.subTest(invalid=invalid):
                entry = Entry.parse(payload | invalid)
                self.assertEqual((entry.url, entry.comments_url), ("", ""))

    async def test_pagination(self) -> None:
        entry = {
            "id": 5,
            "title": "Dog",
            "content": "Walk",
            "status": "unread",
            "feed": {"title": "Dogs"},
        }
        fetch = AsyncMock(side_effect=[{"entries": [entry]}, {"entries": []}])

        with patch.object(endpoints, "request", fetch):
            pages = [
                page
                async for page in endpoints.entries(
                    Mock(), resource="/v1/entries", statuses=("read", "unread"), limit=1
                )
            ]

        self.assertEqual(len(pages), 1)
        queries = [
            parse_qs(urlsplit(call.kwargs["resource"]).query)
            for call in fetch.call_args_list
        ]
        self.assertEqual(
            queries[0],
            {
                "direction": ["desc"],
                "order": ["id"],
                "status": ["read", "unread"],
                "limit": ["1"],
            },
        )
        self.assertEqual(queries[1], queries[0] | {"before_entry_id": ["5"]})

    async def test_empty_page_and_invalid_response(self) -> None:
        for payload, error in (
            ({"entries": []}, None),
            ({"entries": None}, AssertionError),
        ):
            with (
                self.subTest(payload=payload),
                patch.object(
                    endpoints,
                    "request",
                    AsyncMock(return_value=payload),
                ) as fetch,
            ):
                first = anext(
                    endpoints.entries(
                        Mock(), resource="/v1/entries", statuses=(), limit=None
                    ),
                    None,
                )
                if error is None:
                    self.assertIsNone(await first)
                else:
                    with self.assertRaises(error):
                        await first
                self.assertEqual(
                    parse_qs(urlsplit(fetch.call_args.kwargs["resource"]).query),
                    {"direction": ["desc"], "order": ["id"]},
                )

    async def test_request_retries(self) -> None:
        for method, failure, attempts in (
            (HTTPMethod.GET, URLError("offline"), 3),
            (HTTPMethod.GET, HTTPError("", 503, "busy", HTTPMessage(), BytesIO()), 3),
            (
                HTTPMethod.GET,
                HTTPError("", 404, "missing", HTTPMessage(), BytesIO()),
                1,
            ),
            (HTTPMethod.PUT, URLError("offline"), 1),
            (HTTPMethod.PUT, HTTPError("", 503, "busy", HTTPMessage(), BytesIO()), 1),
            (HTTPMethod.GET, ValueError("invalid JSON"), 1),
        ):
            with self.subTest(method=method, failure=failure):
                opener = Mock(spec=OpenerDirector)
                opener.open.side_effect = failure
                client = Client(
                    url="https://dogs.invalid",
                    opener=opener,
                    timeout=10,
                    retry_base_delay=0,
                )
                with self.assertRaises(type(failure)):
                    await request(client, resource="/v1/entries", method=method)
                self.assertEqual(opener.open.call_count, attempts)

    async def test_request_response(self) -> None:
        for payload, expected in ((b'{"dog": 1}', {"dog": 1}), (b"", None)):
            with self.subTest(payload=payload):
                opener = Mock(spec=OpenerDirector)
                response = BytesIO(payload)
                opener.open.return_value = response
                client = Client(
                    url="https://dogs.invalid",
                    opener=opener,
                    timeout=10,
                    retry_base_delay=0,
                )
                self.assertEqual(
                    await request(client, resource="/v1/entries"), expected
                )
                self.assertTrue(response.closed)
