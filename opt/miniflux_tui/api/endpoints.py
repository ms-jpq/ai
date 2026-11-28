from collections.abc import AsyncIterator, Iterable
from http import HTTPMethod
from urllib.parse import urlencode

from .client import Client, request
from .data import (
    Category,
    Entry,
    Feed,
    Status,
    parse_array,
    parse_category,
    parse_entry,
    parse_feed,
)


async def categories(client: Client) -> tuple[Category, ...]:
    return tuple(
        map(
            parse_category,
            parse_array(await request(client, resource="/v1/categories")),
        )
    )


async def feeds(client: Client, *, category_id: int | None = None) -> tuple[Feed, ...]:
    resource = (
        "/v1/feeds" if category_id is None else f"/v1/categories/{category_id}/feeds"
    )
    return tuple(map(parse_feed, parse_array(await request(client, resource=resource))))


async def entry(client: Client, *, entry_id: int) -> Entry:
    return parse_entry(await request(client, resource=f"/v1/entries/{entry_id}"))


async def entries(
    client: Client,
    *,
    resource: str,
    statuses: tuple[Status, ...],
    limit: int | None = None,
) -> AsyncIterator[tuple[Entry, ...]]:
    query: dict[str, str | int | tuple[Status, ...]] = {
        "direction": "desc",
        "order": "id",
        "status": statuses,
    }
    if limit is not None:
        query["limit"] = limit

    while True:
        match await request(
            client, resource=resource + "?" + urlencode(query, doseq=True)
        ):
            case {"entries": []}:
                return
            case {"entries": list(items)}:
                page = tuple(map(parse_entry, items))
                query["before_entry_id"] = page[-1].id
                yield page
            case value:
                assert False, value


async def update_entries(
    client: Client, *, entry_ids: Iterable[int], status: Status
) -> None:
    await request(
        client,
        resource="/v1/entries",
        method=HTTPMethod.PUT,
        body={"entry_ids": tuple(entry_ids), "status": status},
    )
