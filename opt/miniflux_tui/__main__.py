from argparse import ArgumentParser, ArgumentTypeError, Namespace
from asyncio import run
from contextlib import suppress
from curses import curs_set, error, use_default_colors, window, wrapper

from .browser.run import interact


def _run(
    screen: window,
    *,
    url: str,
    reading_width: int,
    column_ratios: tuple[int, int, int],
) -> None:
    screen.keypad(True)
    screen.nodelay(True)
    with suppress(error):
        curs_set(0)
    with suppress(error):
        use_default_colors()
    run(
        interact(
            screen, url=url, reading_width=reading_width, column_ratios=column_ratios
        )
    )


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise ArgumentTypeError("must be a positive integer")
    return number


def _parse_args() -> Namespace:
    parser = ArgumentParser()
    parser.add_argument("url")
    parser.add_argument(
        "--reading-width",
        type=_positive_int,
        default=80,
        help="maximum article width in reading mode (default: %(default)s)",
    )
    parser.add_argument(
        "--column-ratios",
        type=_positive_int,
        nargs=3,
        default=(1, 3, 5),
        metavar=("PARENT", "CURRENT", "PREVIEW"),
        help="relative column widths; root uses CURRENT and PREVIEW (default: %(default)s)",
    )
    return parser.parse_args()


def _main() -> None:
    args = _parse_args()
    parent, current, preview = args.column_ratios
    with suppress(KeyboardInterrupt):
        wrapper(
            _run,
            url=args.url,
            reading_width=args.reading_width,
            column_ratios=(parent, current, preview),
        )


if __name__ == "__main__":
    _main()
