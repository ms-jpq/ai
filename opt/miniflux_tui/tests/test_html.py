from curses import A_BOLD, A_ITALIC, A_UNDERLINE
from unittest import TestCase

from ..ranger.html import rows


class HtmlTests(TestCase):
    def test_source_line_breaks_reflow_across_inline_styles(self) -> None:
        compact = '<p>Take the <a href="/walk"><b>long way</b></a> home.<br>Rest.</p>'
        indented = """
            <p>Take the
                <a href="/walk"><b>long
                    way</b></a>
                home.<br>Rest.</p>
        """
        for width in (8, 80):
            with self.subTest(width=width):
                expected, actual = (
                    rows(html, width=width, base_url="https://dogs.invalid")
                    for html in (compact, indented)
                )
                self.assertEqual(actual, expected)
                self.assertEqual(actual[-1][0][0], "Rest.")

    def test_structured_blocks(self) -> None:
        for html, width, expected in (
            (
                "<ul><li>one two three</li><li>four</li></ul>",
                10,
                ["• one two", "  three", "• four"],
            ),
            (
                "<blockquote><ol><li>one two</li><li>three</li></ol></blockquote>",
                10,
                ["| 1. one", "|    two", "| 2. three"],
            ),
            ("<pre>if x:\n\ty()\n\nend</pre>", 10, ["if x:", "    y()", "", "end"]),
            ("<blockquote>犬</blockquote>", 1, ["�"]),
        ):
            with self.subTest(html=html, width=width):
                self.assertEqual(
                    [
                        "".join(text for text, _ in row)
                        for row in rows(html, width=width)
                    ],
                    expected,
                )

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
                ((("dog", A_UNDERLINE),),),
            ),
        )
        for html, width, expected in cases:
            with self.subTest(html=html, width=width):
                actual = tuple(
                    tuple((text, style.attrs) for text, style in row)
                    for row in rows(html, width=width)
                )
                self.assertEqual(actual, expected)

    def test_nonpositive_width(self) -> None:
        for width in (0, -1):
            with self.subTest(width=width), self.assertRaises(ValueError):
                tuple(rows("dog", width=width))

    def test_inline_link_destinations(self) -> None:
        cases = (
            (
                '<a href="https://dogs.invalid/walk">Walk</a>',
                "Walk",
                "https://dogs.invalid/walk",
            ),
            (
                'Before <a href="/walk"><b>Walk</b></a> after',
                "Before Walk after",
                "https://dogs.invalid/walk",
            ),
            ('<a href="../walk">Walk</a>', "Walk", "https://dogs.invalid/walk"),
            (
                '<a href="?a=1&amp;b=2">Walk</a>',
                "Walk",
                "https://dogs.invalid/articles/dog?a=1&b=2",
            ),
            ('<a>Walk</a> <a href="">Nap</a>', "Walk Nap", None),
            ('<a href="/walk">Walk', "Walk", "https://dogs.invalid/walk"),
            ('<script><a href="/hidden">hidden</a></script>Dog', "Dog", None),
            ('<a href="/walk\x1bbad">Walk</a>', "Walk", None),
        )
        for html, expected, target in cases:
            with self.subTest(html=html):
                rendered = tuple(
                    tuple(row)
                    for row in rows(
                        html, width=80, base_url="https://dogs.invalid/articles/dog"
                    )
                )
                actual = "\n".join("".join(text for text, _ in row) for row in rendered)
                self.assertEqual(actual, expected)
                links = [
                    (text, style.url)
                    for row in rendered
                    for text, style in row
                    if style.url
                ]
                self.assertEqual(links, [("Walk", target)] if target else [])
