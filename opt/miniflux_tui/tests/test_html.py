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
            ('<a href="/dog">dog</a>', 20, ((("dog", A_UNDERLINE),),)),
        )
        for html, width, expected in cases:
            with self.subTest(html=html, width=width):
                self.assertEqual(tuple(map(tuple, rows(html, width=width))), expected)

    def test_nonpositive_width(self) -> None:
        for width in (0, -1):
            with self.subTest(width=width), self.assertRaises(ValueError):
                tuple(rows("dog", width=width))
