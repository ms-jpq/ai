from curses import KEY_ENTER, KEY_RIGHT
from dataclasses import replace
from unittest import TestCase

from ..browser.catalog import Folder
from ..browser.keymap import Action, resolve
from ..browser.nav import update
from ..browser.paging import append_page, fail_load
from ..browser.state import (
    State,
    View,
    entry_statuses,
    initialize,
    preview_view,
    refresh_preview,
    selected,
    selection,
)
from .fixtures import entry


class StateTests(TestCase):
    def test_update_distinguishes_omission_from_clearing(self) -> None:
        view = View(folder=Folder(title="Dogs", children=()), items=())
        state = State(
            preview=view,
            anchor=1,
            article_rectangle=(3, 4, 0, 0),
            read=frozenset({1}),
            reading=True,
            scroll=2,
            scroll_end=3,
            message="dogs",
        )
        self.assertEqual(state.update(), state)
        self.assertEqual(
            state.update(
                preview=None,
                anchor=None,
                article_rectangle=None,
                read=frozenset(),
                reading=False,
                scroll=0,
                scroll_end=0,
                message="",
            ),
            State(message=""),
        )

    def test_uppercase_v_selects_from_the_top_through_the_cursor(self) -> None:
        items = tuple(entry(i) for i in range(4))
        state = initialize(Folder(title="Dogs", children=items))
        for key in "jjV":
            state = update(state, action=resolve(ord(key), prefix=False))
        self.assertEqual(state.stack[-1].cursor, 2)
        self.assertEqual(selection(state), range(3))
        self.assertEqual(update(state, action=Action.TOGGLE_READ).read, {0, 1, 2})

    def test_unbound_key_cancels_pending_prefix(self) -> None:
        action = Action.IGNORE
        resolved = []
        for key in "g?ggj":
            action = resolve(ord(key), prefix=action is Action.PREFIX)
            resolved.append(action)
        self.assertEqual(
            resolved,
            [Action.PREFIX, Action.IGNORE, Action.PREFIX, Action.TOP, Action.DOWN],
        )

    def test_shift_j_and_k_mark_the_departing_entry_in_either_mode(self) -> None:
        items = (entry(1), entry(2), entry(3))
        folder = Folder(title="Dogs", children=items)
        for reading in (False, True):
            for key, start, end in (("J", 1, 2), ("K", 1, 0), ("J", 2, 2), ("K", 0, 0)):
                with self.subTest(reading=reading, key=key, start=start):
                    view = View(folder=folder, items=items, cursor=start)
                    state = State(stack=(view,), reading=reading, scroll=4)
                    action = resolve(ord(key), prefix=False)
                    result = update(state, action=action)
                    self.assertEqual(result.stack[-1].cursor, end)
                    self.assertEqual(result.read, {items[start].id})
                    self.assertEqual(result.reading, reading)
                    self.assertEqual(result.scroll, 4 if start == end else 0)

    def test_server_status_preserves_pending_and_unrelated_entries(self) -> None:
        state = State(read=frozenset({1, 2, 4}))
        items = (entry(1), entry(2), replace(entry(3), status="read"))
        self.assertEqual(
            state.update(statuses=entry_statuses(items, pending={1})).read, {1, 3, 4}
        )
        self.assertEqual(
            state.update(statuses=entry_statuses(items, pending=frozenset())).read,
            {3, 4},
        )

    def test_enter_toggles_article_reading_without_losing_position(self) -> None:
        for key in (ord("\n"), ord("\r"), KEY_ENTER):
            with self.subTest(key=key):
                action = resolve(key, prefix=False)
                self.assertEqual(action, Action.TOGGLE_READING)
                folder = Folder(title="Dogs", children=(entry(1), entry(2)))
                initial = State(
                    stack=(View(folder=folder, items=folder.children or (), cursor=1),),
                    scroll=4,
                    anchor=1,
                )
                reading = update(initial, action=action)
                self.assertTrue(reading.reading)
                self.assertEqual(reading.read, {2})
                self.assertIsNone(reading.anchor)
                browser = update(reading, action=action)
                self.assertFalse(browser.reading)
                self.assertEqual(browser.stack, initial.stack)
                self.assertEqual(browser.scroll, 4)
                self.assertEqual(browser.read, {2})
                self.assertEqual(update(browser, action=action), reading)

    def test_open_aliases_do_not_toggle_out_of_reading(self) -> None:
        state = replace(
            initialize(Folder(title="Dogs", children=(entry(1),))), reading=True
        )
        for key in (ord("l"), KEY_RIGHT):
            with self.subTest(key=key):
                action = resolve(key, prefix=False)
                self.assertEqual(action, Action.OPEN)
                self.assertEqual(update(state, action=action), state)

    def test_quarter_page_keys_in_list_and_article(self) -> None:
        items = tuple(entry(i) for i in range(40))
        folder = Folder(title="Dogs", children=items)
        for key, direction in (("u", -1), ("d", 1)):
            action = resolve(ord(key), prefix=False)
            for page_size, step in ((1, 1), (3, 1), (20, 5), (23, 5)):
                for reading in (False, True):
                    with self.subTest(key=key, page_size=page_size, reading=reading):
                        state = State(
                            stack=(View(folder=folder, items=items, cursor=10),),
                            reading=reading,
                            scroll=10,
                        )
                        result = update(state, action=action, page_size=page_size)
                        self.assertEqual(
                            result.scroll if reading else result.stack[-1].cursor,
                            10 + direction * step,
                        )

    def test_quarter_page_stays_within_list_bounds(self) -> None:
        for items in ((), (entry(1),)):
            for action in (Action.QUARTER_UP, Action.QUARTER_DOWN):
                with self.subTest(items=items, action=action):
                    folder = Folder(title="Dogs", children=items)
                    state = State(stack=(View(folder=folder, items=items),))
                    self.assertEqual(
                        update(state, action=action, page_size=24).stack[-1].cursor, 0
                    )

    def test_back_preserves_root_and_returns_to_parent(self) -> None:
        root = View(folder=Folder(title="~", children=()), items=())
        child = View(folder=Folder(title="Dogs", children=()), items=(entry(1),))
        for stack, reading, expected_stack, expected_preview in (
            ((root,), False, (root,), None),
            ((root, child), True, (root, child), None),
            ((root, child), False, (root,), child),
        ):
            with self.subTest(stack=stack, reading=reading):
                state = State(stack=stack, reading=reading, anchor=0, scroll=4)
                result = update(state, action=Action.BACK)
                self.assertEqual(result.stack, expected_stack)
                self.assertIs(result.preview, expected_preview)
                self.assertFalse(result.reading)
                self.assertIsNone(result.anchor)
                self.assertEqual(result.scroll, 0)

    def test_visual_read_selection_ignores_folders_and_unloaded_rows(self) -> None:
        folder = Folder(title="Dogs", children=())
        items = (entry(1), folder, entry(2), entry(3))
        for anchor, cursor, expected in (
            (0, 2, {2}),
            (2, 0, {2}),
            (2, 9, {1, 2, 3}),
            (8, 9, {1}),
        ):
            with self.subTest(anchor=anchor, cursor=cursor):
                state = State(
                    stack=(View(folder=folder, items=items, cursor=cursor),),
                    anchor=anchor,
                    read=frozenset({1}),
                )
                result = update(state, action=Action.TOGGLE_READ)
                self.assertEqual(result.read, expected)
                self.assertIsNone(result.anchor)

    def test_open_empty_and_unloaded_folders(self) -> None:
        for action in (Action.OPEN, Action.TOGGLE_READING):
            for children, descends in (((), False), (None, True), ((entry(1),), True)):
                with self.subTest(action=action, children=children):
                    folder = Folder(title="Dogs", children=children)
                    state = initialize(Folder(title="~", children=(folder,)))
                    result = update(state, action=action)
                    self.assertFalse(result.reading)
                    self.assertEqual(len(result.stack), 2 if descends else 1)
                    if descends:
                        self.assertIs(result.stack[-1].folder, folder)
                        self.assertEqual(result.stack[-1].items, children or ())
            empty = initialize(Folder(title="Dogs", children=()))
            self.assertEqual(update(empty, action=action), empty)

    def test_load_result_updates_retained_view_and_rejects_obsolete_token(self) -> None:
        folder = Folder(title="Dogs", children=None)
        view = View(folder=folder, items=(), more=True)
        for preview in (None, view):
            with self.subTest(preview=preview):
                state = State(stack=(view,), preview=preview)
                result = append_page(
                    state, items=(entry(1),), token=view.token, page_size=10
                )
                self.assertIs(result.preview, result.stack[-1] if preview else None)
                self.assertEqual(result.stack[-1].items, (entry(1),))
                failed = fail_load(state, token=view.token, message="offline")
                self.assertIs(failed.preview, failed.stack[-1] if preview else None)
                self.assertFalse(failed.stack[-1].more)
                self.assertEqual(failed.message, "offline")
                self.assertEqual(
                    append_page(state, items=(entry(1),), token=object(), page_size=10),
                    state,
                )
                self.assertEqual(
                    fail_load(state, token=object(), message="offline"),
                    replace(state, message="offline"),
                )

    def test_read_selection_and_back(self) -> None:
        state = initialize(Folder(title="Dogs", children=(entry(1), entry(2))))
        state = update(state, action=Action.VISUAL)
        state = update(state, action=Action.DOWN)
        self.assertEqual(tuple(selection(state)), (0, 1))
        state = update(state, action=Action.TOGGLE_READ)
        self.assertEqual(state.read, {1, 2})
        self.assertIsNone(state.anchor)
        state = update(state, action=Action.OPEN)
        self.assertTrue(state.reading)
        state = update(state, action=Action.BACK)
        self.assertFalse(state.reading)
        self.assertEqual(len(state.stack), 1)

    def test_empty_folder_and_cursor_bounds(self) -> None:
        state = initialize(Folder(title="Dogs", children=()))
        for action in (Action.UP, Action.DOWN, Action.BACK, Action.OPEN):
            state = update(state, action=action)
            self.assertEqual(state.stack[-1].cursor, 0)
            self.assertIsNone(selected(state.stack[-1]))
            self.assertFalse(state.reading)

    def test_preview_page_survives_descent(self) -> None:
        folder = Folder(title="Dogs", children=None)
        state = refresh_preview(initialize(Folder(title="~", children=(folder,))))
        preview = preview_view(state, folder=folder)
        items = tuple(entry(i) for i in range(10))
        state = append_page(state, items=items, token=preview.token, page_size=10)
        state = update(state, action=Action.OPEN)
        self.assertEqual(state.stack[-1].items, items)
        self.assertIs(state.stack[-1].token, preview.token)
        self.assertTrue(state.stack[-1].more)
        state = replace(
            state, stack=(*state.stack[:-1], replace(state.stack[-1], cursor=99))
        )
        state = append_page(state, items=(), token=preview.token, page_size=10)
        self.assertFalse(state.stack[-1].more)
        self.assertEqual(state.stack[-1].cursor, len(items) - 1)
