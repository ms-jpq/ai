from time import monotonic

INTERVAL = 0.1
_FRAMES = ("", "", "", "")


def frame() -> str:
    return _FRAMES[int(monotonic() / INTERVAL) % len(_FRAMES)] + " "
