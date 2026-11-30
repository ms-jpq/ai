from curses import (
    KEY_DOWN,
    KEY_ENTER,
    KEY_LEFT,
    KEY_NPAGE,
    KEY_PPAGE,
    KEY_RIGHT,
    KEY_UP,
)
from enum import Enum, auto


class Action(Enum):
    IGNORE = auto()
    PREFIX = auto()
    QUIT = auto()
    BACK = auto()
    OPEN = auto()
    TOGGLE_READING = auto()
    OPEN_LINK = auto()
    OPEN_MINIFLUX = auto()
    OPEN_COMMENTS = auto()
    DOWN = auto()
    UP = auto()
    PAGE_DOWN = auto()
    PAGE_UP = auto()
    QUARTER_DOWN = auto()
    QUARTER_UP = auto()
    TOP = auto()
    BOTTOM = auto()
    VISUAL = auto()
    SELECT_TO_TOP = auto()
    REFRESH = auto()
    CANCEL = auto()
    READ_NEXT = auto()
    MARK_AND_DOWN = auto()
    MARK_AND_UP = auto()
    TOGGLE_READ = auto()


_KEYS = {
    Action.QUIT: (ord("q"),),
    Action.BACK: (ord("h"), KEY_LEFT),
    Action.OPEN: (ord("l"), KEY_RIGHT),
    Action.TOGGLE_READING: (ord("\n"), ord("\r"), KEY_ENTER),
    Action.OPEN_LINK: (ord("o"),),
    Action.OPEN_MINIFLUX: (ord("O"),),
    Action.OPEN_COMMENTS: (ord("c"),),
    Action.DOWN: (ord("j"), KEY_DOWN),
    Action.UP: (ord("k"), KEY_UP),
    Action.PAGE_DOWN: (KEY_NPAGE, ord("}")),
    Action.PAGE_UP: (KEY_PPAGE, ord("{")),
    Action.QUARTER_DOWN: (ord("d"),),
    Action.QUARTER_UP: (ord("u"),),
    Action.TOP: (ord("g"),),
    Action.BOTTOM: (ord("G"),),
    Action.VISUAL: (ord("v"),),
    Action.SELECT_TO_TOP: (ord("V"),),
    Action.REFRESH: (ord("r"),),
    Action.CANCEL: (ord("\x1b"),),
    Action.READ_NEXT: (ord("n"),),
    Action.MARK_AND_DOWN: (ord("J"),),
    Action.MARK_AND_UP: (ord("K"),),
    Action.TOGGLE_READ: (ord(" "),),
}

BINDINGS = {key: action for action, keys in _KEYS.items() for key in keys}


def resolve(code: int, *, prefix: bool) -> Action:
    action = BINDINGS.get(code, Action.IGNORE)
    if action == Action.TOP and not prefix:
        return Action.PREFIX
    return action
