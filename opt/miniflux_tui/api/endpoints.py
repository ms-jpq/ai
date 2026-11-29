from collections.abc import AsyncIterator, Callable, Iterable
from http import HTTPMethod
from urllib.parse import urlencode

from .client import Client, request
from .data import Category, Entry, Feed, Status


async def _records[T](
    client: Client, *, resource: str, parse: Callable[[object], T]
) -> tuple[T, ...]:
    value = await request(client, resource=resource)
    assert isinstance(value, list), value
    return tuple(map(parse, value))


async def categories(client: Client) -> tuple[Category, ...]:
    return await _records(client, resource="/v1/categories", parse=Category.parse)


async def feeds(client: Client, *, category_id: int | None = None) -> tuple[Feed, ...]:
    resource = (
        "/v1/feeds" if category_id is None else f"/v1/categories/{category_id}/feeds"
    )
    return await _records(client, resource=resource, parse=Feed.parse)


async def entry(client: Client, *, entry_id: int) -> Entry:
    return Entry.parse(await request(client, resource=f"/v1/entries/{entry_id}"))


async def entries(
    client: Client,
    *,
    resource: str,
    statuses: tuple[Status, ...],
    limit: int | None = None,
) -> AsyncIterator[tuple[Entry, ...]]:
    query = [("direction", "desc"), ("order", "id")]
    query.extend(("status", status) for status in statuses)
    if limit is not None:
        query.append(("limit", str(limit)))

    first_page = resource + "?" + urlencode(query)
    page_url = first_page
    while True:
        match await request(client, resource=page_url):
            case {"entries": []}:
                return
            case {"entries": list(items)}:
                page = tuple(map(Entry.parse, items))
                page_url = f"{first_page}&before_entry_id={page[-1].id}"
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
