from dataclasses import replace
from unittest import TestCase

from ..api.data import Entry
from ..browser.state import Folder, State, View, append_page, fail_load, update
from ..ranger.keymap import Action, resolve


def _entry(identifier: int) -> Entry:
    return Entry(
        id=identifier, title="Dog", content="Nap", status="unread", feed_title="Dogs"
    )


class StateTests(TestCase):
    def test_quarter_page_keys_in_list_and_article(self) -> None:
        items = tuple(_entry(i) for i in range(40))
        folder = Folder(title="Dogs", children=items)
        for key, direction in (("u", -1), ("d", 1)):
            action, prefix = resolve(ord(key), prefix=False)
            assert action is not None
            self.assertFalse(prefix)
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
        for items in ((), (_entry(1),)):
            for action in (Action.QUARTER_UP, Action.QUARTER_DOWN):
                with self.subTest(items=items, action=action):
                    folder = Folder(title="Dogs", children=items)
                    state = State(stack=(View(folder=folder, items=items),))
                    self.assertEqual(
                        update(state, action=action, page_size=24).stack[-1].cursor, 0
                    )

    def test_back_preserves_root_and_returns_to_parent(self) -> None:
        root = View(folder=Folder(title="~", children=()), items=())
        child = View(folder=Folder(title="Dogs", children=()), items=(_entry(1),))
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
        items = (_entry(1), folder, _entry(2), _entry(3))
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
        for children, descends in (((), False), (None, True), ((_entry(1),), True)):
            with self.subTest(children=children):
                folder = Folder(title="Dogs", children=children)
                state = State(
                    stack=(
                        View(
                            folder=Folder(title="~", children=(folder,)),
                            items=(folder,),
                        ),
                    )
                )
                result = update(state, action=Action.OPEN)
                self.assertEqual(len(result.stack), 2 if descends else 1)
                if descends:
                    self.assertIs(result.stack[-1].folder, folder)
                    self.assertEqual(result.stack[-1].items, children or ())

    def test_load_result_updates_retained_view_and_rejects_obsolete_token(self) -> None:
        folder = Folder(title="Dogs", children=None)
        view = View(folder=folder, items=(), more=True, loading=True)
        state = State(stack=(view,), preview=view)
        result = append_page(state, items=(_entry(1),), token=view.token)
        self.assertIs(result.preview, result.stack[-1])
        self.assertFalse(result.stack[-1].loading)
        self.assertEqual(result.stack[-1].items, (_entry(1),))
        failed = fail_load(state, token=view.token, message="offline")
        self.assertIs(failed.preview, failed.stack[-1])
        self.assertFalse(failed.stack[-1].more)
        self.assertFalse(failed.stack[-1].loading)
        self.assertEqual(failed.message, "offline")
        self.assertEqual(append_page(state, items=(), token=object()), state)
        self.assertEqual(
            fail_load(state, token=object(), message="offline"),
            replace(state, message="offline"),
        )
