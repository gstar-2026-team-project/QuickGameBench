"""PNG encoding: exact, whichever way a frame is stored."""

import struct
import zlib

import numpy as np

from framework import png


def _decode(data: bytes) -> np.ndarray:
    """Just enough of a PNG decoder for what png.py writes: 8-bit RGB or palette, no filtering."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    chunks, i = {}, 8
    while i < len(data):
        length, kind = struct.unpack(">I4s", data[i:i + 8])
        chunks[kind] = data[i + 8:i + 8 + length]
        i += 12 + length
    w, h, _depth, color_type = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    channels = 3 if color_type == 2 else 1
    rows = np.frombuffer(zlib.decompress(chunks[b"IDAT"]), np.uint8).reshape(h, 1 + w * channels)
    assert not rows[:, 0].any()  # no filtering
    pixels = rows[:, 1:]
    if color_type == 3:
        return np.frombuffer(chunks[b"PLTE"], np.uint8).reshape(-1, 3)[pixels]
    return pixels.reshape(h, w, 3)


def test_a_flat_drawing_is_stored_with_a_palette_and_exactly():
    rng = np.random.default_rng(0)
    colors = rng.integers(0, 256, (20, 3), dtype=np.uint8)
    frame = colors[rng.integers(0, 20, (96, 128))]
    data = png.encode_indexed(frame)
    assert data[25] == 3  # colour type 3: palette
    assert np.array_equal(_decode(data), frame)
    assert len(data) < len(png.encode(frame, level=1))


def test_a_frame_with_many_colours_falls_back_to_rgb_exactly():
    frame = np.random.default_rng(1).integers(0, 256, (64, 64, 3), dtype=np.uint8)
    data = png.encode_indexed(frame)
    assert data[25] == 2  # colour type 2: RGB
    assert np.array_equal(_decode(data), frame)
