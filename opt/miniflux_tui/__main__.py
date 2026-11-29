from argparse import ArgumentParser, Namespace
from asyncio import run
from contextlib import suppress
from curses import curs_set, error, use_default_colors, window, wrapper

from .browser.run import interact


def _run(
    screen: window,
    *,
    url: str,
    reading_width: int,
    reading_padding: int,
    scrolloff: int,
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
            screen,
            url=url,
            reading_width=reading_width,
            reading_padding=reading_padding,
            scrolloff=scrolloff,
            column_ratios=column_ratios,
        )
    )


def _parse_args() -> Namespace:
    parser = ArgumentParser()
    parser.add_argument("url")
    parser.add_argument(
        "--scrolloff",
        type=int,
        default=3,
        metavar="ROWS",
        help="keep this many rows above and below the list cursor when possible (default: %(default)s)",
    )
    parser.add_argument(
        "--reading-padding",
        type=int,
        default=3,
        metavar="ROWS",
        help="blank rows above and below the article in single-column mode (default: %(default)s)",
    )
    parser.add_argument(
        "--reading-width",
        type=int,
        default=80,
        help="maximum article width in reading mode (default: %(default)s)",
    )
    parser.add_argument(
        "--column-ratios",
        type=int,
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
            reading_padding=args.reading_padding,
            scrolloff=args.scrolloff,
            column_ratios=(parent, current, preview),
        )


if __name__ == "__main__":
    _main()
