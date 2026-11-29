from collections.abc import Iterator
from contextlib import contextmanager
from curses import A_BOLD, A_DIM, A_REVERSE
from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock, patch

from ..api.data import Status
from ..browser import repr as display
from ..browser import spinner
from ..browser.keymap import Action
from ..browser.repr import render
from ..browser.state import Folder, State, View, update
from ..ranger import tui
from .fixtures import entry


def _article_state(
    content: str, *, reading: bool = False, status: Status = "read"
) -> State:
    article = replace(entry(1), content=content, status=status)
    folder = Folder(title="Dogs", children=(article,))
    return State(stack=(View(folder=folder, items=(article,)),), reading=reading)


@contextmanager
def _terminal(*, height: int = 24, width: int = 80) -> Iterator[tuple[Mock, Mock]]:
    screen = Mock()
    screen.getmaxyx.return_value = height, width
    pad = Mock()
    with (
        patch("curses.ACS_VLINE", 124, create=True),
        patch.object(tui, "newpad", return_value=pad),
        patch.object(tui, "doupdate"),
    ):
        yield screen, pad


class RenderTests(TestCase):
    def test_custom_column_ratios(self) -> None:
        state = _article_state("Nap")
        folder = state.stack[0].folder
        parent = View(folder=Folder(title="~", children=(folder,)), items=(folder,))
        nested = replace(state, stack=(parent, *state.stack))
        for current, expected in (
            (state, ((15, 0), (46, 16))),
            (nested, ((20, 0), (10, 21), (30, 32))),
        ):
            with self.subTest(depth=len(current.stack)):
                screen = Mock()
                screen.getmaxyx.return_value = 24, 62
                with patch.object(display, "draw") as draw_mock:
                    render(
                        screen,
                        state=current,
                        reading_width=40,
                        column_ratios=(2, 1, 3),
                    )
                rectangles = draw_mock.call_args.kwargs["rectangles"][1:-1]
                self.assertEqual(
                    tuple((span, x) for _, span, _, x in rectangles), expected
                )

    def test_reading_column_is_centred_and_capped(self) -> None:
        content = "x" * 200
        state = _article_state(content, reading=True)
        cases = tuple((width, 80) for width in (160, 161, 82, 81, 80, 40, 1, 0)) + (
            (160, 20),
            (160, 120),
            (20, 120),
        )
        for width, reading_width in cases:
            with self.subTest(width=width, reading_width=reading_width):
                screen = Mock()
                screen.getmaxyx.return_value = 24, width
                with patch.object(display, "draw") as draw_mock:
                    _, page_size = render(
                        screen,
                        state=state,
                        reading_width=reading_width,
                        column_ratios=(1, 3, 5),
                    )
                rectangles = draw_mock.call_args.kwargs["rectangles"]
                self.assertEqual(len(rectangles), 3)
                height, span, y, x = rectangles[1]
                painted = max(0, span - 1)
                self.assertEqual(painted, min(reading_width, max(0, width - 1)))
                self.assertLessEqual(abs(x - (width - x - painted)), 1)
                self.assertLessEqual(x + span, width)
                self.assertEqual((height, y, page_size), (22, 1, 22))
                contents = draw_mock.call_args.kwargs["contents"]
                article = tuple("".join(text for text, _ in row) for row in contents[1])
                self.assertEqual("".join(article), content)
                self.assertTrue(all(len(line) <= max(1, painted) for line in article))
                self.assertEqual(
                    "".join(text for row in contents[0] for text, _ in row),
                    "Dogs / Dog",
                )

    def test_reading_draws_no_listing_or_divider(self) -> None:
        with _terminal(width=160) as (screen, pad):
            render(
                screen,
                state=_article_state("Nap", reading=True),
                reading_width=80,
                column_ratios=(1, 3, 5),
            )
        screen.erase.assert_called_once()
        screen.vline.assert_not_called()
        text = "".join(call.args[0] for call in pad.addstr.call_args_list)
        self.assertIn("Nap", text)
        self.assertNotIn("● Dog", text)
        self.assertNotIn("○ Dog", text)

    def test_enter_again_restores_listing_and_side_preview(self) -> None:
        state = _article_state("Nap")
        screen = Mock()
        screen.getmaxyx.return_value = 24, 160
        for expected_columns in (3, 4):
            state = update(state, action=Action.TOGGLE_READING)
            with patch.object(display, "draw") as draw_mock:
                state, _ = render(
                    screen, state=state, reading_width=80, column_ratios=(1, 3, 5)
                )
            contents = draw_mock.call_args.kwargs["contents"]
            self.assertEqual(len(contents), expected_columns)
        listing = "".join(text for row in contents[1] for text, _ in row)
        preview = "".join(text for row in contents[2] for text, _ in row)
        self.assertIn("Dog", listing)
        self.assertEqual(preview, "Nap")
        self.assertFalse(state.reading)

    def test_loading_glyph_does_not_inherit_selection_style(self) -> None:
        view = View(
            folder=Folder(title="Dogs", children=None),
            items=(),
            more=True,
            loading=True,
        )
        rows = tuple(
            display._listing(
                view,
                read=frozenset(),
                height=1,
                loading=True,
                selected_style=tui.Style(A_BOLD | A_REVERSE),
            )
        )
        self.assertEqual(tuple(rows[0])[0][1], A_DIM)

    def test_loading_styles_match_in_current_and_preview_columns(self) -> None:
        folder = Folder(title="Dogs", children=None)
        view = View(folder=folder, items=(), more=True, loading=True)
        parent = View(folder=Folder(title="~", children=(folder,)), items=(folder,))
        state = State(stack=(parent, view), anchor=0, message="")
        screen = Mock()
        screen.getmaxyx.return_value = 24, 80
        captured: list[tuple[tuple[str, tui.Style], ...]] = []

        with (
            patch.object(display, "draw") as draw_mock,
            patch.object(spinner, "frame", return_value=" "),
        ):
            render(screen, state=state, reading_width=80, column_ratios=(1, 3, 5))
            columns = draw_mock.call_args.kwargs["contents"][1:-1]
            for column in columns:
                captured.extend(tuple(row) for row in column)
        icons = [
            (text, style) for row in captured for text, style in row if text == " "
        ]
        self.assertGreaterEqual(len(icons), 2)
        self.assertTrue(all(style == A_DIM for _, style in icons))

    def test_loading_frames_cycle_and_idle_placeholder_stays_still(self) -> None:
        folder = Folder(title="Dogs", children=None)
        for loading in (False, True):
            view = View(folder=folder, items=(), more=True, loading=loading)
            frames = []
            for tick in range(5):
                with patch.object(
                    spinner,
                    "monotonic",
                    return_value=(tick + 0.5) * spinner.INTERVAL,
                ):
                    rows = display._listing(
                        view, read=frozenset(), height=1, loading=True
                    )
                    frames.append("".join(text for row in rows for text, _ in row))
            self.assertEqual(
                frames,
                [glyph + " " for glyph in ""] if loading else ["…"] * 5,
            )

    def test_article(self) -> None:
        state = _article_state(
            "<p>A <b>good dog</b>.</p><p>Walks.</p>", status="unread"
        )
        with _terminal() as (screen, pad):
            updated, page_size = render(
                screen, state=state, reading_width=80, column_ratios=(1, 3, 5)
            )
        text = "".join(call.args[0] for call in pad.addstr.call_args_list)
        self.assertIn("Dogs", text)
        self.assertIn("● Dog", text)
        self.assertIn("A good dog.", text)
        self.assertIn("Walks.", text)
        self.assertIn("Σ 1 | ● 1", text)
        self.assertEqual(page_size, 22)
        self.assertEqual(updated.scroll_end, 0)

    def test_small_terminal(self) -> None:
        for height, width in ((0, 0), (1, 1), (2, 1)):
            with self.subTest(height=height, width=width):
                screen = Mock()
                screen.getmaxyx.return_value = height, width
                with (
                    patch("curses.ACS_VLINE", 124, create=True),
                    patch.object(tui, "newpad") as newpad,
                    patch.object(tui, "doupdate"),
                ):
                    _, page_size = render(
                        screen, state=State(), reading_width=80, column_ratios=(1, 3, 5)
                    )
                self.assertEqual(page_size, 1)
                newpad.assert_not_called()

    def test_article_scroll_is_clamped(self) -> None:
        state = replace(_article_state("<p>Walk.</p>" * 20, reading=True), scroll=1000)
        with _terminal(height=8, width=40) as (screen, _):
            updated, page_size = render(
                screen, state=state, reading_width=80, column_ratios=(1, 3, 5)
            )
        self.assertEqual(page_size, 6)
        self.assertGreater(updated.scroll_end, 0)
        self.assertEqual(updated.scroll, updated.scroll_end)

    def test_terminal_error_propagates(self) -> None:
        screen = Mock()
        screen.getmaxyx.return_value = 24, 80
        with (
            patch("curses.ACS_VLINE", 124, create=True),
            patch.object(tui, "newpad", side_effect=OSError("terminal unavailable")),
            self.assertRaisesRegex(OSError, "terminal unavailable"),
        ):
            render(screen, state=State(), reading_width=80, column_ratios=(1, 3, 5))
