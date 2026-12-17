import struct
import zlib
from datetime import UTC, datetime, timedelta, timezone

import numpy as np
import pytest
from fakes import make_frame, png_bytes, solid_frame

from cocbot.errors import CorruptImageError, ScreenshotError, WrongResolutionError
from cocbot.geometry import Size
from cocbot.screencap import PNG_SIGNATURE, decode_frame, encode_png, extract_png, save_png

SIZE = Size(1280, 720)
NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@pytest.fixture(scope="module")
def png() -> bytes:
    return png_bytes(solid_frame(SIZE, (10, 20, 30)))


def test_synthetic_png_decodes_to_a_bgr_frame(png):
    frame = decode_frame(png, SIZE)
    assert frame.shape == (720, 1280, 3)
    assert frame.dtype == np.uint8
    assert frame[0, 0].tolist() == [10, 20, 30]
    assert frame[719, 1279].tolist() == [10, 20, 30]


def test_noise_frame_round_trips_losslessly():
    original = make_frame(SIZE, seed=1)
    assert np.array_equal(decode_frame(encode_png(original), SIZE), original)


def test_text_prefix_is_stripped(png):
    raw = b"WARNING: linker: libdvm.so has text relocations.\r\n" + png
    assert extract_png(raw) == png
    assert decode_frame(raw, SIZE).shape == (720, 1280, 3)


def test_signature_far_into_the_output_is_not_accepted(png):
    with pytest.raises(CorruptImageError):
        decode_frame(b"x" * 600 + png, SIZE)


def test_crlf_mangled_bytes_are_reported_as_text_mode(png):
    mangled = png.replace(b"\n", b"\r\n")
    assert PNG_SIGNATURE not in mangled
    with pytest.raises(CorruptImageError, match="text mode"):
        decode_frame(mangled, SIZE)


def test_truncated_png(png):
    with pytest.raises(CorruptImageError, match="truncated"):
        decode_frame(png[:-20], SIZE)


def test_empty_output():
    with pytest.raises(ScreenshotError, match="empty output") as info:
        decode_frame(b"", SIZE)
    assert type(info.value) is ScreenshotError


def test_error_text_instead_of_an_image():
    with pytest.raises(CorruptImageError) as info:
        decode_frame(b"error: device offline", SIZE)
    # The first 16 bytes are hex-dumped for diagnosis.
    assert b"error: device of".hex(" ") in str(info.value)


def test_random_bytes():
    rng = np.random.default_rng(7)
    with pytest.raises(CorruptImageError):
        decode_frame(rng.integers(0, 256, 4096, dtype=np.uint8).tobytes(), SIZE)


def test_valid_frame_but_damaged_body(png):
    damaged = png[:8] + b"\x00" * (len(png) - 16) + png[-8:]
    with pytest.raises(CorruptImageError):
        decode_frame(damaged, SIZE)


def test_portrait_frame_is_a_wrong_resolution():
    portrait = png_bytes(solid_frame(Size(720, 1280), (1, 2, 3)))
    with pytest.raises(WrongResolutionError, match="rotat") as info:
        decode_frame(portrait, SIZE)
    assert info.value.expected == SIZE
    assert info.value.actual == Size(720, 1280)
    assert info.value.transient is False


def test_frame_of_another_instance_is_a_wrong_resolution():
    other = png_bytes(solid_frame(Size(1080, 2272), (1, 2, 3)))
    with pytest.raises(WrongResolutionError) as info:
        decode_frame(other, SIZE)
    assert info.value.expected == SIZE
    assert info.value.actual == Size(1080, 2272)
    assert "1080x2272" in str(info.value)
    assert "rotat" not in str(info.value)


def test_all_black_frame_is_rejected_unless_allowed():
    black = png_bytes(solid_frame(SIZE, (0, 0, 0)))
    with pytest.raises(ScreenshotError, match="blank frame") as info:
        decode_frame(black, SIZE)
    assert info.value.transient is True
    assert decode_frame(black, SIZE, reject_blank=False).max() == 0


def test_save_png_name_and_round_trip(tmp_path):
    frame = make_frame(SIZE, seed=2)
    path = save_png(frame, tmp_path / "captures" / "nested", "village", NOW)
    assert path == tmp_path / "captures" / "nested" / "20260102-030405-000_village.png"
    assert np.array_equal(decode_frame(path.read_bytes(), SIZE), frame)


def test_save_png_uses_utc(tmp_path):
    local = datetime(2026, 1, 2, 5, 4, 5, tzinfo=timezone(timedelta(hours=2)))
    path = save_png(make_frame(Size(8, 8), 3), tmp_path, "x", local)
    assert path.name == "20260102-030405-000_x.png"


def test_save_png_names_carry_milliseconds(tmp_path):
    frame = make_frame(Size(8, 8), 3)
    names = [
        save_png(frame, tmp_path, "x", NOW.replace(microsecond=us)).name
        for us in (1_000, 333_999, 999_999)
    ]
    assert names == [
        "20260102-030405-001_x.png",
        "20260102-030405-333_x.png",
        "20260102-030405-999_x.png",
    ]


def test_save_png_sequence_number(tmp_path):
    frame = make_frame(Size(8, 8), 3)
    assert save_png(frame, tmp_path, "x", NOW, sequence=7).name == "20260102-030405-000_x_00007.png"
    assert save_png(frame, tmp_path, "x", NOW, sequence=10000).name == (
        "20260102-030405-000_x_10000.png"
    )
    for bad in (-1, 100000):
        with pytest.raises(ValueError, match="sequence"):
            save_png(frame, tmp_path, "x", NOW, sequence=bad)


def test_save_png_appends_a_suffix_on_collision(tmp_path):
    frame = make_frame(Size(16, 16), seed=3)
    names = [save_png(frame, tmp_path, "shot", NOW).name for _ in range(3)]
    assert names == [
        "20260102-030405-000_shot.png",
        "20260102-030405-000_shot_2.png",
        "20260102-030405-000_shot_3.png",
    ]


def test_save_png_never_overwrites_an_existing_file(tmp_path):
    existing = tmp_path / "20260102-030405-000_shot_00001.png"
    existing.write_bytes(b"keep me")
    path = save_png(make_frame(Size(8, 8), 3), tmp_path, "shot", NOW, sequence=1)
    assert path.name == "20260102-030405-000_shot_00001_2.png"
    assert existing.read_bytes() == b"keep me"


@pytest.mark.parametrize("label", ["../x", "a.b", "", "UPPER", "a b", "x" * 41, "a/b", "a\\b"])
def test_save_png_rejects_unsafe_labels(tmp_path, label):
    with pytest.raises(ValueError):
        save_png(make_frame(Size(8, 8), 4), tmp_path / "out", label, NOW)
    assert not (tmp_path / "out").exists()


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(kind + payload)
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)


def png_with_header_size(width: int, height: int) -> bytes:
    """Well-formed PNG container whose header declares ``width`` x ``height`` pixels."""
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    body = zlib.compress(b"\x00" * 64)
    return (
        PNG_SIGNATURE
        + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", body)
        + png_chunk(b"IEND", b"")
    )


def test_absurd_header_size_is_a_corrupt_image_not_an_opencv_error():
    # OpenCV raises cv2.error here instead of returning None.
    with pytest.raises(CorruptImageError, match="could not be decoded") as info:
        decode_frame(png_with_header_size(100_000, 100_000), SIZE)
    assert info.value.transient is True
