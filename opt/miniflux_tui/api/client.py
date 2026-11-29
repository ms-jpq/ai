from asyncio import sleep, to_thread
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from http import HTTPMethod, HTTPStatus
from json import dumps, loads
from netrc import netrc
from posixpath import sep
from random import uniform
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import (
    HTTPBasicAuthHandler,
    HTTPPasswordMgrWithPriorAuth,
    OpenerDirector,
    Request,
    build_opener,
)


def _netrc_auth() -> HTTPBasicAuthHandler:
    passwords = HTTPPasswordMgrWithPriorAuth()
    credentials = netrc()

    class _Auth(HTTPBasicAuthHandler):
        def http_request(self, req: Request) -> Request:
            hostname = urlsplit(req.full_url).hostname or ""
            if auth := credentials.authenticators(hostname):
                login, _, password = auth
                passwords.add_password(
                    None,
                    uri=req.full_url,
                    user=login,
                    passwd=password,
                    is_authenticated=True,
                )
            return super().http_request(req)

        https_request = http_request

    return _Auth(passwords)


@dataclass(frozen=True, slots=True)
class Client:
    url: str
    opener: OpenerDirector = field(repr=False)
    timeout: float
    retry_base_delay: float


@contextmanager
def connect(
    url: str, *, timeout: float = 10, retry_base_delay: float = 0.25
) -> Iterator[Client]:
    with closing(build_opener(_netrc_auth())) as opener:
        opener.addheaders += [
            ("Accept", "application/json"),
            ("Content-Type", "application/json"),
        ]
        yield Client(
            url=url.rstrip(sep),
            opener=opener,
            timeout=timeout,
            retry_base_delay=retry_base_delay,
        )


def _receive(client: Client, *, req: Request) -> object:
    try:
        with client.opener.open(req, timeout=client.timeout) as rsp:
            return loads(payload) if (payload := rsp.read()) else None
    except HTTPError as error:
        error.close()
        raise


async def request(
    client: Client,
    *,
    resource: str,
    method: HTTPMethod = HTTPMethod.GET,
    body: object = None,
    retries: int = 2,
) -> object:
    req = Request(
        client.url + resource,
        method=method,
        data=None if body is None else dumps(body, ensure_ascii=False).encode(),
    )

    for attempt in range(retries + 1):
        try:
            return await to_thread(_receive, client, req=req)
        except (URLError, TimeoutError, ConnectionError) as error:
            if (
                method != HTTPMethod.GET
                or attempt == retries
                or (
                    isinstance(error, HTTPError)
                    and error.code not in range(HTTPStatus.INTERNAL_SERVER_ERROR, 600)
                )
            ):
                raise

        delay = client.retry_base_delay * 2**attempt
        await sleep(uniform(delay / 2.0, delay))
    return None
