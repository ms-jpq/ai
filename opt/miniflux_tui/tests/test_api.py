from asyncio import run
from http import HTTPMethod
from http.client import HTTPMessage
from io import BytesIO
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import OpenerDirector

from ..api import endpoints
from ..api.client import Client, request


class ApiTests(TestCase):
    def test_pagination(self) -> None:
        entry = {
            "id": 5,
            "title": "Dog",
            "content": "Walk",
            "status": "unread",
            "feed": {"title": "Dogs"},
        }
        fetch = AsyncMock(side_effect=[{"entries": [entry]}, {"entries": []}])

        async def collect() -> list[object]:
            return [
                page
                async for page in endpoints.entries(
                    Mock(), resource="/v1/entries", statuses=("read", "unread"), limit=1
                )
            ]

        with patch.object(endpoints, "request", fetch):
            pages = run(collect())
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

    def test_empty_page_and_invalid_response(self) -> None:
        async def first() -> object:
            return await anext(
                endpoints.entries(Mock(), resource="/v1/entries", statuses=()), None
            )

        for payload, error in (
            ({"entries": []}, None),
            ({"entries": None}, AssertionError),
        ):
            with self.subTest(payload=payload), patch.object(
                endpoints,
                "request",
                AsyncMock(return_value=payload),
            ) as fetch:
                if error is None:
                    self.assertIsNone(run(first()))
                else:
                    with self.assertRaises(error):
                        run(first())
                self.assertEqual(
                    parse_qs(urlsplit(fetch.call_args.kwargs["resource"]).query),
                    {"direction": ["desc"], "order": ["id"]},
                )

    def test_request_retries(self) -> None:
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
                    run(request(client, resource="/v1/entries", method=method))
                self.assertEqual(opener.open.call_count, attempts)

    def test_request_response(self) -> None:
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
                self.assertEqual(run(request(client, resource="/v1/entries")), expected)
                self.assertTrue(response.closed)
