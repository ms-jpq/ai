from curses import A_BOLD, A_ITALIC, A_UNDERLINE
from unittest import TestCase

from ..browser.html import rows


class HtmlTests(TestCase):
    def test_styled_rows(self) -> None:
        cases = (
            ("", 10, ((("", 0),),)),
            (" \t ", 10, ((("", 0),),)),
            (
                "<p>dog <b>walk</b> now</p>",
                6,
                ((("dog", 0),), (("walk", A_BOLD),), (("now", 0),)),
            ),
            (
                "<b>dog<i>walk</i></b>",
                20,
                ((("dog", A_BOLD), ("walk", A_BOLD | A_ITALIC)),),
            ),
            (
                "<b>dog<i>walk</b>home</i>",
                20,
                ((("dog", A_BOLD), ("walk", A_BOLD | A_ITALIC), ("home", 0)),),
            ),
            ("<script>bad</script><style>bad</style>dog", 20, ((("dog", 0),),)),
            ("<p>one</p><p>two</p>", 20, ((("one", 0),), (("", 0),), (("two", 0),))),
            ("a &amp; b", 20, ((("a & b", 0),),)),
            ("<h1>dog</h1>", 20, ((("dog", A_BOLD),),)),
            (
                '<a href="/dog">dog</a>',
                20,
                ((("dog", A_UNDERLINE),), (("/dog", A_ITALIC),)),
            ),
        )
        for html, width, expected in cases:
            with self.subTest(html=html, width=width):
                self.assertEqual(tuple(map(tuple, rows(html, width=width))), expected)

    def test_nonpositive_width(self) -> None:
        for width in (0, -1):
            with self.subTest(width=width), self.assertRaises(ValueError):
                tuple(rows("dog", width=width))

    def test_link_destinations_on_italic_separate_lines(self) -> None:
        cases = (
            (
                '<a href="https://dogs.invalid/walk">Walk</a>',
                "Walk\nhttps://dogs.invalid/walk",
            ),
            (
                'Before <a href="/walk"><b>Walk</b></a> after',
                "Before Walk\nhttps://dogs.invalid/walk\nafter",
            ),
            ('<a href="../walk">Walk</a>', "Walk\nhttps://dogs.invalid/walk"),
            (
                '<a href="?a=1&amp;b=2">Walk</a>',
                "Walk\nhttps://dogs.invalid/articles/dog?a=1&b=2",
            ),
            ('<a>Walk</a> <a href="">Nap</a>', "Walk Nap"),
            ('<a href="/walk">Walk', "Walk\nhttps://dogs.invalid/walk"),
            ('<script><a href="/hidden">hidden</a></script>Dog', "Dog"),
        )
        for html, expected in cases:
            with self.subTest(html=html):
                rendered = tuple(
                    tuple(row)
                    for row in rows(
                        html, width=80, base_url="https://dogs.invalid/articles/dog"
                    )
                )
                actual = "\n".join("".join(text for text, _ in row) for row in rendered)
                self.assertEqual(actual, expected)
                for row in rendered:
                    for text, style in row:
                        if text.startswith("https://"):
                            self.assertEqual(style, A_ITALIC)
