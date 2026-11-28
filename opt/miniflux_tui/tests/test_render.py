from curses import A_BOLD, A_DIM, A_REVERSE
from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock, patch

from ..api.data import Entry
from ..browser import repr as display
from ..browser.repr import render
from ..browser.state import Folder, State, View
from ..ranger import tui


class RenderTests(TestCase):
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
            patch.object(display, "_loading_frame", return_value=" "),
        ):
            render(screen, state=state)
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
                    display,
                    "monotonic",
                    return_value=(tick + 0.5) * display.FRAME_INTERVAL,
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
        entry = Entry(
            id=1,
            title="Dog",
            content="<p>A <b>good dog</b>.</p><p>Walks.</p>",
            status="unread",
            feed_title="Dogs",
        )
        folder = Folder(title="Dogs", children=(entry,))
        state = State(stack=(View(folder=folder, items=(entry,)),), message="")
        screen = Mock()
        screen.getmaxyx.return_value = 24, 80
        pad = Mock()
        with (
            patch("curses.ACS_VLINE", 124, create=True),
            patch.object(tui, "newpad", return_value=pad),
            patch.object(tui, "doupdate"),
        ):
            updated, page_size = render(screen, state=state)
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
                    _, page_size = render(screen, state=State())
                self.assertEqual(page_size, 1)
                newpad.assert_not_called()

    def test_article_scroll_is_clamped(self) -> None:
        entry = Entry(
            id=1,
            title="Dog",
            content="<p>Walk.</p>" * 20,
            status="read",
            feed_title="Dogs",
        )
        folder = Folder(title="Dogs", children=(entry,))
        state = State(stack=(View(folder=folder, items=(entry,)),), scroll=1000)
        screen = Mock()
        screen.getmaxyx.return_value = 8, 40
        with (
            patch("curses.ACS_VLINE", 124, create=True),
            patch.object(tui, "newpad", return_value=Mock()),
            patch.object(tui, "doupdate"),
        ):
            updated, page_size = render(screen, state=replace(state, reading=True))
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
            render(screen, state=State())
