from contextlib import redirect_stderr
from curses import window
from io import StringIO
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch

from .. import __main__ as cli


class MainTests(TestCase):
    def test_url_reaches_terminal(self) -> None:
        url = "https://dogs.invalid/miniflux"
        for args, width, padding, scrolloff, ratios in (
            ([], 80, 3, 3, (1, 3, 5)),
            (
                ["--reading-width", "0", "--column-ratios", "-1", "0", "5"],
                0,
                3,
                3,
                (-1, 0, 5),
            ),
            (
                [
                    "--reading-width",
                    "112",
                    "--scrolloff",
                    "7",
                    "--reading-padding",
                    "0",
                    "--column-ratios",
                    "2",
                    "4",
                    "7",
                ],
                112,
                0,
                7,
                (2, 4, 7),
            ),
        ):
            with (
                self.subTest(args=args),
                patch("sys.argv", ["miniflux-tui", url, *args]),
                patch.object(cli, "wrapper") as wrapper,
            ):
                cli._main()
            wrapper.assert_called_once_with(
                cli._run,
                url=url,
                reading_width=width,
                reading_padding=padding,
                scrolloff=scrolloff,
                column_ratios=ratios,
            )

    def test_display_options_reach_browser(self) -> None:
        screen = Mock(spec=window)
        url = "https://dogs.invalid/miniflux"
        with (
            patch.object(cli, "curs_set"),
            patch.object(cli, "use_default_colors"),
            patch.object(cli, "interact", new_callable=AsyncMock) as interact,
        ):
            cli._run(
                screen,
                url=url,
                reading_width=112,
                reading_padding=2,
                scrolloff=3,
                column_ratios=(2, 4, 7),
            )
        interact.assert_awaited_once_with(
            screen,
            url=url,
            reading_width=112,
            reading_padding=2,
            scrolloff=3,
            column_ratios=(2, 4, 7),
        )

    def test_invalid_arguments_do_not_open_terminal(self) -> None:
        url = "https://dogs.invalid"
        for args in (
            [],
            [url, "extra"],
            [url, "--reading-width", "1.5"],
            [url, "--column-ratios", "1", "3.5", "5"],
            [url, "--column-ratios", "1", "3"],
            [url, "--column-ratios", "1", "3", "5", "7"],
        ):
            with (
                self.subTest(args=args),
                patch("sys.argv", ["miniflux-tui", *args]),
                patch.object(cli, "wrapper") as wrapper,
                redirect_stderr(StringIO()),
                self.assertRaises(SystemExit) as error,
            ):
                cli._main()
            self.assertEqual(error.exception.code, 2)
            wrapper.assert_not_called()

    def test_interrupt_exits_cleanly(self) -> None:
        with (
            patch("sys.argv", ["miniflux-tui", "https://dogs.invalid"]),
            patch.object(cli, "wrapper", side_effect=KeyboardInterrupt),
        ):
            cli._main()

    def test_launcher_arguments_outside_project(self) -> None:
        launcher = Path(__file__).resolve().parents[1] / "miniflux-tui.sh"
        with TemporaryDirectory() as directory:
            for args, status in ((["--help"], 0), ([], 2)):
                with self.subTest(args=args):
                    result = run(
                        [launcher, *args], cwd=directory, capture_output=True, text=True
                    )
                    self.assertEqual(result.returncode, status, result.stderr)
                    self.assertIn("usage:", result.stdout + result.stderr)
