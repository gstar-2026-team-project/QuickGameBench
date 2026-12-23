"""PNG encoding with only the standard library and numpy, for kept frames and solvers' screenshots."""

import struct
import zlib

import numpy as np


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def encode(rgb: np.ndarray, level: int = 6) -> bytes:
    """An RGB image (height × width × 3, uint8) as PNG bytes."""
    h, w = rgb.shape[:2]
    rows = np.zeros((h, 1 + w * 3), np.uint8)  # each row starts with filter type 0 (none)
    rows[:, 1:] = rgb.reshape(h, w * 3)
    header = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # 8 bits per channel, RGB
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(rows.tobytes(), level)) + _chunk(b"IEND", b"")


def encode_indexed(rgb: np.ndarray, level: int = 9) -> bytes:
    """An RGB image as the smallest exact PNG we can make simply: one byte per pixel and a palette when it has
    at most 256 colours, as the games' flat drawings do, and full RGB otherwise. For recordings, not the stream."""
    h, w = rgb.shape[:2]
    flat = rgb.reshape(-1, 3).astype(np.uint32)
    colors, index = np.unique(flat[:, 0] << 16 | flat[:, 1] << 8 | flat[:, 2], return_inverse=True)
    if len(colors) > 256:
        return encode(rgb, level)
    palette = np.stack([colors >> 16, colors >> 8 & 255, colors & 255], axis=1).astype(np.uint8).tobytes()
    rows = np.zeros((h, 1 + w), np.uint8)  # each row starts with filter type 0 (none)
    rows[:, 1:] = index.reshape(h, w)
    header = struct.pack(">IIBBBBB", w, h, 8, 3, 0, 0, 0)  # 8-bit palette indices
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"PLTE", palette)
            + _chunk(b"IDAT", zlib.compress(rows.tobytes(), level)) + _chunk(b"IEND", b""))
