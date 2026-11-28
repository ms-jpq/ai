from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from .. import __main__ as cli


class MainTests(TestCase):
    def test_url_reaches_terminal(self) -> None:
        url = "https://dogs.invalid/miniflux"
        with (
            patch("sys.argv", ["miniflux-tui", url]),
            patch.object(cli, "wrapper") as wrapper,
        ):
            cli._main()
        wrapper.assert_called_once_with(cli._run, url=url)

    def test_invalid_arguments_do_not_open_terminal(self) -> None:
        for args in ([], ["https://dogs.invalid", "extra"]):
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
