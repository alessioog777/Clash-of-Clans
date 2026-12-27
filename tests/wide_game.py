"""A game on a 16:9 screen for the tests: real pictures of one (``data/wide``), shown by a
fake window. Names of players and clans are covered; parts of the map nobody looks at are flat."""

from functools import cache

import cv2
import numpy as np
from fakes import FakeClock, FakeWindow, FakeWindowApi
from frames import DATA_DIR

from cocbot.config import Config
from cocbot.geometry import Frame, Point, Size
from cocbot.images import read_image
from cocbot.window import GameWindow, WindowDevice
from cocbot.window_fit import clients_to_try

# The size the pictures were taken at, and the one of a small 16:9 screen (1366x768).
TAKEN = Size(1613, 907)
SMALL = Size(1147, 645)
# Windows and the night village were taken later the same day, a little smaller.
LATER = Size(1607, 904)
# From the screenshot of a player, 28.12.
PLAYER = Size(1587, 893)
HWND = FakeWindow().hwnd


@cache
def _picture(name: str) -> Frame:
    fine = DATA_DIR / "wide" / f"{name}.jpg"  # small texts and cards need the better kind
    image = read_image(fine if fine.is_file() else fine.with_suffix(".webp"))
    assert image is not None
    assert Size(image.shape[1], image.shape[0]) in (TAKEN, LATER, PLAYER)
    return image


def wide_picture(name: str, size: Size = TAKEN, how: int = cv2.INTER_LINEAR) -> Frame:
    """At ``TAKEN`` as large as it was taken. ``how``: nobody knows how soft the game draws a
    smaller picture, so more than one way."""
    if size == TAKEN:
        return _picture(name).copy()
    return cv2.resize(_picture(name), (size.width, size.height), interpolation=how)


class WideGame:
    """The real device on a window that shows ``picture``, as large as the user has made it."""

    def __init__(self, config: Config, picture: Frame) -> None:
        self.clock = FakeClock()
        size = Size(picture.shape[1], picture.shape[0])
        # On a small screen the window stays one step larger than the picture, as the bot
        # leaves it; a larger one is as the user has pulled it.
        client = size
        if size.height < 750:
            steps = [c for c in clients_to_try(Size(1200, 750), wide=True) if c.height < 750]
            client = next(c for c in reversed(steps) if c.height >= size.height)
        self.client = client
        self.api = FakeWindowApi([FakeWindow(client=client, surface=size)])
        self.api.surface_for = lambda _client: size
        window = self.window = GameWindow(self.api, config.window, sleep=self.clock.sleep)
        window._fitted = HWND
        self.device = WindowDevice(
            window, screenshot_retries=0, retry_backoff_s=0, sleep=self.clock.sleep
        )
        self.show(picture)

    def show(self, picture: Frame) -> None:
        self.picture = picture
        whole = np.zeros((self.client.height, self.client.width, 3), np.uint8)
        whole[: picture.shape[0], : picture.shape[1]] = picture
        self.api.frames = [whole]

    @property
    def layout(self) -> str:
        view = self.device._eye.view
        assert view is not None
        return view.layout.name

    def tapped(self, point: Point) -> Point | None:
        """Where a tap at ``point`` of the last frame arrives; None: nothing was sent."""
        self.api.calls.clear()
        self.device.tap(point)
        return next((call[2] for call in self.api.calls if call[0] == "mouse_down"), None)


def lands(game: WideGame, point: Point, x: int, y: int, px: int = 12) -> bool:
    """Whether a tap at ``point`` arrives near (x, y) of the picture 750 pixels high."""
    at, unit = game.tapped(point), game.picture.shape[0] / 750
    return at is not None and abs(at.x / unit - x) <= px and abs(at.y / unit - y) <= px


def best_place(image: Frame, template: Frame, scales) -> tuple[float, tuple[float, float]]:
    """(score, centre) of the best place of ``template`` anywhere in ``image``."""
    best = (0.0, (0.0, 0.0))
    for scale in scales:
        wanted = template
        if scale != 1:
            h, w = template.shape[:2]
            wanted = cv2.resize(template, (round(w * scale), round(h * scale)))
        result = np.nan_to_num(cv2.matchTemplate(image, wanted, cv2.TM_CCOEFF_NORMED))
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score > best[0]:
            h, w = wanted.shape[:2]
            best = (float(score), (x + w / 2, y + h / 2))
    return best
