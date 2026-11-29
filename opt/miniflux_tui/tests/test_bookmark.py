from dataclasses import replace
from json import dumps
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ..api.data import Category, Feed
from ..browser import bookmark
from ..browser.catalog import Folder, Item
from ..browser.state import State, View
from .fixtures import entry


class BookmarkTests(TestCase):
    def test_nested_article_roundtrip(self) -> None:
        article = replace(entry(8), content="Private article")
        category = Category(id=2, title="Dogs")
        feed = Feed(id=3, title="Walks", category_id=2)
        folders = (
            Folder(title="~", children=()),
            Folder(title="Categories", children=None, source="categories"),
            Folder(title="Dogs", children=None, source=category),
            Folder(title="Walks", children=None, source=feed),
        )
        targets: tuple[Item, ...] = (*folders[1:], article)
        state = State(
            stack=tuple(
                View(folder=folder, items=(item,))
                for folder, item in zip(folders, targets, strict=True)
            ),
            reading=True,
            scroll=7,
            read=frozenset({8}),
            anchor=0,
            message="Transient",
        )
        captured = bookmark.capture(state)
        self.assertEqual(
            [location.target for location in captured.locations],
            ["categories", "category/2", "feed/3", "entry/8"],
        )
        with TemporaryDirectory() as directory:
            file = Path(directory) / "nested" / "position.json"
            bookmark.write(file, bookmark=captured)
            self.assertEqual(bookmark.read(file), captured)
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("Private article", file.read_text())
            self.assertNotIn("Transient", file.read_text())
            bookmark.write(file, bookmark=replace(captured, scroll=9))
            self.assertEqual(bookmark.read(file), replace(captured, scroll=9))
            self.assertEqual(tuple(file.parent.iterdir()), (file,))

    def test_root_and_missing(self) -> None:
        with TemporaryDirectory() as directory:
            file = Path(directory) / "position.json"
            self.assertIsNone(bookmark.read(file))
            file.write_text(dumps({"version": 1}))
            self.assertIsNone(bookmark.read(file))
            captured = bookmark.capture(State())
            bookmark.write(file, bookmark=captured)
            self.assertEqual(bookmark.read(file), captured)
            with self.assertRaises(IsADirectoryError):
                bookmark.read(Path(directory))

    def test_malformed_schema(self) -> None:
        with TemporaryDirectory() as directory:
            file = Path(directory) / "position.json"
            location: dict[str, object] = {
                "target": "",
                "cursor": 0,
                "offset": 0,
            }
            valid = {
                "version": 2,
                "locations": [location],
                "reading": False,
                "scroll": 0,
            }
            for invalid in (
                {},
                valid | {"version": 3},
                valid | {"version": True},
                valid | {"reading": 1},
                valid | {"locations": [location, {}]},
                *(
                    valid | {"locations": [location | change]}
                    for change in (
                        {"target": "unknown"},
                        {"target": False},
                        {"target": {"kind": "feed", "id": 3}},
                    )
                ),
            ):
                with self.subTest(invalid=invalid):
                    file.write_text(dumps(invalid))
                    self.assertIsNone(bookmark.read(file))
            file.write_text("{")
            self.assertIsNone(bookmark.read(file))
            self.assertEqual(
                bookmark.Bookmark.parse(valid | {"scroll": -1}),
                bookmark.Bookmark(
                    locations=(bookmark.Location(target="", cursor=0, offset=0),),
                    reading=False,
                    scroll=-1,
                ),
            )

    def test_failed_replace_preserves_previous_bookmark(self) -> None:
        with TemporaryDirectory() as directory:
            file = Path(directory) / "position.json"
            captured = bookmark.capture(State())
            bookmark.write(file, bookmark=captured)
            with patch.object(
                Path, "replace", side_effect=OSError("disk")
            ), self.assertRaises(OSError):
                bookmark.write(file, bookmark=replace(captured, scroll=8))
            self.assertEqual(bookmark.read(file), captured)
            self.assertEqual(tuple(file.parent.iterdir()), (file,))

    def test_path_is_repository_relative_and_per_server(self) -> None:
        file = bookmark.path("https://dogs.invalid/miniflux/")
        self.assertEqual(file, bookmark.path("https://dogs.invalid/miniflux"))
        self.assertNotEqual(file, bookmark.path("https://dogs.invalid/other"))
        self.assertEqual(
            file.parent,
            Path(bookmark.__file__).resolve().parents[3] / "var" / "miniflux-tui",
        )
        with patch.object(Path, "cwd", side_effect=AssertionError("cwd dependency")):
            self.assertEqual(file, bookmark.path("https://dogs.invalid/miniflux"))
