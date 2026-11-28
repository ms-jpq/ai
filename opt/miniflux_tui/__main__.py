from argparse import ArgumentParser, Namespace
from asyncio import run
from contextlib import suppress
from curses import curs_set, error, use_default_colors, window, wrapper

from .browser.run import interact


def _run(screen: window, *, url: str) -> None:
    screen.keypad(True)
    screen.nodelay(True)
    with suppress(error):
        curs_set(0)
    with suppress(error):
        use_default_colors()
    run(interact(screen, url=url))


def _parse_args() -> Namespace:
    parser = ArgumentParser()
    parser.add_argument("url")
    return parser.parse_args()


def _main() -> None:
    args = _parse_args()
    with suppress(KeyboardInterrupt):
        wrapper(_run, url=args.url)


if __name__ == "__main__":
    _main()
