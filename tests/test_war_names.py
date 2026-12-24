import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from war_team_frames import NAMES, panel_frame, team_frame, write

from cocbot import war_names as names
from cocbot.errors import CommandTimeout, ToolNotFoundError, VisionError
from cocbot.geometry import Point
from cocbot.proc import CommandResult
from cocbot.war_names import NameText, names_as_text
from cocbot.war_team import team_page, title_name, war_panel


def crops(top=229, **more):
    return [row.name for row in team_page(team_frame(top, **more)).rows]


def clan(text, ground=(60, 70, 80)):
    crop = np.full((29, 203, 3), ground, np.uint8)
    write(crop, text, Point(20, 22), (190, 243, 255))
    return crop


# --- pictures --------------------------------------------------------------------------------
def test_a_name_of_the_list_is_only_like_itself():
    # The same enemies on a page scrolled further.
    first, later = crops(), crops(218)
    for i, one in enumerate(first):
        for j, other in enumerate(later):
            assert names.same_list_name(one, other) is (i == j), (NAMES[i], NAMES[j])


@pytest.mark.parametrize(("likeness", "same"), [(0.816, True), (0.75, False)])
def test_the_limit_between_two_names_of_the_list(monkeypatch, likeness, same):
    # 0.816: one enemy of a real list on two pages; 0.75: the most alike two enemies in it.
    monkeypatch.setattr(names, "similarity", lambda first, second: likeness)
    one = crops()[0]
    assert names.same_list_name(one, one) is same


def test_without_a_name_nothing_is_the_same():
    empty = np.full((32, 272, 3), 90, np.uint8)
    assert not names.same_list_name(empty, empty)
    speck = empty.copy()
    speck[14:18, 20:24] = 255
    assert not names.same_list_name(speck, speck)
    assert not names.same_title(empty, empty) and not names.same_clan(empty, empty)


def test_names_without_white_letters_are_compared_in_colour():
    """Emoji are drawn in colour; a very thin name has hardly any white."""
    listed = ("*Lilie", "*Rose", "Caesar", "i")
    first, later = crops(names=listed), crops(218, names=listed)
    assert all(names.white_ink(first[n]).sum() < names.MIN_INK for n in (0, 1, 3))
    for i, one in enumerate(first):
        for j, other in enumerate(later):
            assert names.compare_list_names(one, other) is (i == j), (listed[i], listed[j])
    # The same shape in another colour.
    assert names.compare_list_names(first[0], first[0][:, :, ::-1]) is False


def test_two_pictures_with_nothing_on_them_say_nothing():
    empty = crops(names=("",))[0]
    assert names.compare_list_names(empty, empty) is None
    assert names.compare_list_names(empty, crops()[0]) is False


def test_a_list_name_is_no_title():
    """Like with like only: white glyphs are nothing to the reader of red ones."""
    title = war_panel(panel_frame(6)).title
    listed = crops()[0]
    assert names.red_ink(listed).sum() < names.MIN_INK
    assert names.white_ink(title).sum() < names.MIN_INK


def test_the_hint_from_the_list_to_the_title():
    listed = crops(155, names=(*NAMES[:5], "Fritz", *NAMES[6:]))
    title = title_name(war_panel(panel_frame(6, "Fritz")).title)
    likeness = [names.list_title_likeness(crop, title) for crop in listed]
    assert max(likeness) == likeness[4] >= names.MIN_HINT
    assert all(value < names.MIN_HINT for i, value in enumerate(likeness) if i != 4)
    # A name of another length is not even stretched to the same size.
    assert names.list_title_likeness(crops(names=("Fritz Fritz",))[0], title) == 0


def test_both_clans_make_the_war():
    war = clan("Alpha"), clan("Omega")
    # The map shines through the header.
    again = clan("Alpha", (75, 95, 110)), clan("Omega", (40, 45, 50))
    assert names.same_war(war, again)
    assert not names.same_war(war, (again[0], clan("Sigma")))
    assert not names.same_war(war, (clan("Sigma"), again[1]))


@pytest.mark.parametrize("bad", [None, np.zeros((5, 5), np.uint8), np.zeros((2, 9, 3), np.uint8)])
def test_what_is_no_crop_is_refused(bad):
    with pytest.raises(VisionError):
        names.white_ink(bad)


# --- text ----------------------------------------------------------------------------------
class Reader:
    """Stands for PowerShell: answers with ``texts[(crop, view)]``."""

    def __init__(self, texts, returncode=0, raw=None, words=lambda _view: [0, 9999]):
        self.texts, self.returncode, self.raw = texts, returncode, raw
        # The edges of the words in a form; the whole picture is one word, if not told.
        self.words = words
        self.calls, self.files, self.folder = [], [], None

    def __call__(self, argv, timeout_s):
        self.calls.append((list(argv), timeout_s))
        script = argv[-1]
        self.folder = Path(script.split("-LiteralPath '")[1].split("'")[0])
        self.files = sorted(path.name for path in self.folder.iterdir())
        lines = [
            json.dumps({"file": f"{n}_{v}", "text": t, "words": self.words(v)})
            for (n, v), t in self.texts.items()
        ]
        out = "\r\n".join(lines).encode() if self.raw is None else self.raw
        return CommandResult(tuple(argv), self.returncode, out, b"", 0.1)


def test_all_names_are_read_by_one_process():
    reader = Reader({(0, 0): "Anton", (0, 3): "ANTON", (1, 2): "Berta"})
    assert names_as_text(crops()[:3], runner=reader, timeout_s=9) == [
        NameText("Anton", True),
        NameText("Berta", False),
        NameText(None, False),
    ]
    assert len(reader.calls) == 1 and reader.calls[0][1] == 9
    assert reader.calls[0][0][0] == "powershell.exe"
    assert len(reader.files) == 12
    # The pictures of the names do not stay behind.
    assert not reader.folder.exists()


def test_most_forms_win_and_the_plain_spelling():
    whole = [True] * 4
    assert names._vote(["xx", "Käthi", "", "Kathi"], whole) == NameText("Kathi", True)
    assert names._vote(["Müller", "Müller", "Muellar", ""], whole) == NameText("Müller", True)
    assert names._vote(["one", "two", "", ""], whole) == NameText("one", False)
    assert names._vote(["", " . ", "'", ""], whole) == NameText()


@pytest.mark.parametrize(
    ("read", "sure"),
    [
        ([(0, 11)], True),
        ([(0, 5), (6, 11)], True),
        ([(0, 5)], False),
        ([(6, 11)], False),
        ([], False),
    ],
)
def test_a_name_with_a_word_left_out_is_not_sure(read, sure):
    """All forms may leave out the same word: that they agree proves nothing."""
    name = "Anton Berta"
    ends = [cv2.getTextSize(name[:n], cv2.FONT_HERSHEY_SIMPLEX, 0.62, 2)[0][0] for n in range(12)]

    def words(view):
        scale, border = ((2, 8), (2, 14), (3, 14), (3, 8))[view]
        # A name begins at the left edge of the crop.
        return [(ends[n] + border) * scale for word in read for n in word]

    reader = Reader({(0, view): "Anton" for view in range(4)}, words=words)
    assert names_as_text(crops(names=(name,)), runner=reader) == [NameText("Anton", sure)]


@pytest.mark.parametrize(
    ("read", "shown"),
    [
        ("oHnoN", "ohnon"),
        ("MrBeispiel7", "MrBeispiel7"),
        ("BElSPlEL2", "BEISPIEL2"),
        ("a\x1b[2Jb\n c", "a [2Jb c"),
        ("x" * 99, "x" * names.MAX_TEXT),
    ],
)
def test_clean_text(read, shown):
    assert names.clean_text(read) == shown


@pytest.mark.parametrize("error", [CommandTimeout(["x"], 1), ToolNotFoundError("x"), OSError("x")])
def test_a_recogniser_that_fails_gives_no_text(error):
    def fails(*_):
        raise error

    assert names_as_text(crops()[:2], runner=fails) == [NameText(), NameText()]


@pytest.mark.parametrize(
    "reader",
    [
        Reader({(0, 0): "Anton"}, returncode=3),
        Reader({}, raw=b"not json"),
        Reader({}, raw=b'{"file": "zero", "text": "Anton"}'),
        Reader({}, raw=b"[1]"),
        Reader({(7, 0): "Anton"}),
        Reader({(0, 0): "Anton"}, words=lambda _view: [1, 2, 3]),
    ],
    ids=["no language", "no json", "no such picture", "no entry", "no such crop", "half a word"],
)
def test_a_strange_answer_gives_no_text(reader):
    assert names_as_text(crops()[:1], runner=reader) == [NameText()]


def test_nothing_is_started_without_names_or_for_too_many():
    reader = Reader({})
    assert names_as_text([], runner=reader) == []
    assert names_as_text([crops()[0]] * 61, runner=reader) == [NameText()] * 61
    assert reader.calls == []


@pytest.mark.skipif(sys.platform != "win32", reason="the recogniser of Windows")
def test_the_real_recogniser_never_fails_loudly():
    """Which languages are installed is not known here: a text or none, but no error."""
    [first] = names_as_text(crops()[:1])
    assert first.text is None or isinstance(first.text, str)
