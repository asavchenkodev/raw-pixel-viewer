#!/usr/bin/env python3
"""Generate raw test images for raw-pixel-viewer.

Every file is rendered from the same 640x480 test scene (see README.md), so
any format can be compared against reference.png. Needs numpy (+ Pillow for
the PNG references). Usage: python3 make_test_images.py [out_dir]
"""
import os
import sys

import numpy as np

W, H = 640, 480
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))

BARS = [  # 100% color bars, left to right
    ("white", (255, 255, 255)), ("yellow", (255, 255, 0)), ("cyan", (0, 255, 255)),
    ("green", (0, 255, 0)), ("magenta", (255, 0, 255)), ("red", (255, 0, 0)),
    ("blue", (0, 0, 255)), ("black", (0, 0, 0)),
]


def scene(w=W, h=H, shift=0):
    """Float RGB in 0..1, shape (h, w, 3).

    rows   0..h/2      8 color bars (rolled right by `shift` px)
    rows h/2..5h/8     gray ramp 0 -> 1 left to right
    rows 5h/8..3h/4    red ramp
    rows 3h/4..7h/8    green ramp
    rows 7h/8..h       blue ramp
    top-left 16x16     orientation marker: 1 px black/white checkerboard
    """
    img = np.zeros((h, w, 3), np.float64)
    bw = w // 8
    for i, (_, rgb) in enumerate(BARS):
        x0 = i * bw
        x1 = w if i == 7 else x0 + bw
        img[: h // 2, x0:x1] = np.array(rgb) / 255.0
    if shift:
        img[: h // 2] = np.roll(img[: h // 2], shift, axis=1)
    ramp = np.arange(w) / (w - 1)
    r0, r1, r2, r3 = h // 2, h * 5 // 8, h * 3 // 4, h * 7 // 8
    img[r0:r1] = ramp[None, :, None]
    img[r1:r2, :, 0] = ramp
    img[r2:r3, :, 1] = ramp
    img[r3:, :, 2] = ramp
    yy, xx = np.mgrid[0:16, 0:16]
    img[:16, :16] = ((xx + yy) % 2)[..., None].astype(np.float64)
    return img


def q(x, bits):
    """Quantize 0..1 floats to integers of the given depth."""
    m = (1 << bits) - 1
    return np.clip(np.rint(x * m), 0, m).astype(np.uint16 if bits > 8 else np.uint8)


# ---------- YUV ----------

COEF = {"bt601": (0.299, 0.114), "bt709": (0.2126, 0.0722)}


def rgb_to_yuv(img, matrix="bt601"):
    """Return float Y in 0..1 and signed U, V in -0.5..0.5."""
    kr, kb = COEF[matrix]
    kg = 1 - kr - kb
    r, g, b = img[..., 0], img[..., 1], img[..., 2]
    y = kr * r + kg * g + kb * b
    return y, (b - y) / (2 * (1 - kb)), (r - y) / (2 * (1 - kr))


def qy(y, bits, full):
    """Luma code value: full range 0..2^n-1, limited range 16..235 scaled to n bits."""
    m = (1 << bits) - 1
    v = y * m if full else (16 + 219 * y) * (1 << (bits - 8))
    return np.clip(np.rint(v), 0, m).astype(np.uint16 if bits > 8 else np.uint8)


def qc(c, bits, full):
    """Chroma code value centered at 2^(n-1) (128 for 8-bit)."""
    m = (1 << bits) - 1
    v = (1 << (bits - 1)) + (c * m if full else 224 * c * (1 << (bits - 8)))
    return np.clip(np.rint(v), 0, m).astype(np.uint16 if bits > 8 else np.uint8)


def sub(c, sx, sy):
    """Average-subsample a chroma plane by sx, sy."""
    h, w = c.shape
    return c.reshape(h // sy, sy, w // sx, sx).mean(axis=(1, 3))


def yuv_bytes(fmt, img, bits=8, order="<", msb=False, matrix="bt601", full=True):
    y, u, v = rgb_to_yuv(img, matrix)
    if fmt in ("nv12", "nv21", "i420", "yv12", "p010"):
        sx, sy = 2, 2
    else:
        sx, sy = 2, 1
    Y, U, V = qy(y, bits, full), qc(sub(u, sx, sy), bits, full), qc(sub(v, sx, sy), bits, full)
    if msb:  # MSB-aligned in 16-bit words (P010 style)
        Y, U, V = (p.astype(np.uint16) << (16 - bits) for p in (Y, U, V))
    dt = np.uint8 if bits <= 8 and not msb else np.dtype(order + "u2")

    def b(a):
        return np.ascontiguousarray(a).astype(dt).tobytes()

    if fmt in ("nv12", "nv16", "p010"):
        return b(Y) + b(np.stack([U, V], -1))
    if fmt in ("nv21", "nv61"):
        return b(Y) + b(np.stack([V, U], -1))
    if fmt in ("i420", "yuv422p"):
        return b(Y) + b(U) + b(V)
    if fmt in ("yv12", "yvu422p"):
        return b(Y) + b(V) + b(U)
    Y0, Y1 = Y[:, 0::2], Y[:, 1::2]
    if fmt == "yuyv":
        return b(np.stack([Y0, U, Y1, V], -1))
    if fmt == "uyvy":
        return b(np.stack([U, Y0, V, Y1], -1))
    raise ValueError(fmt)


# ---------- RGB ----------

def rgb_bytes(order, img, alpha=255):
    c = q(img, 8)
    ch = {"r": c[..., 0], "g": c[..., 1], "b": c[..., 2],
          "a": np.full(c.shape[:2], alpha, np.uint8)}
    return np.stack([ch[k] for k in order], -1).tobytes()


# ---------- Bayer ----------

def mosaic(img, pattern, bits):
    """Sample the scene through a CFA. Returns uint16 (h, w) raw values."""
    idx = {"r": 0, "g": 1, "b": 2}
    p = pattern.lower()
    raw = np.zeros(img.shape[:2], np.float64)
    for k, (dy, dx) in enumerate([(0, 0), (0, 1), (1, 0), (1, 1)]):
        raw[dy::2, dx::2] = img[dy::2, dx::2, idx[p[k]]]
    m = (1 << bits) - 1
    return np.clip(np.rint(raw * m), 0, m).astype(np.uint16)


def mipi_raw10(raw):
    """MIPI CSI-2 RAW10: 4 px -> 5 bytes. Bytes 0..3 = P[9:2], byte 4 = P0[1:0] | P1[1:0]<<2 | ..."""
    p = raw.reshape(raw.shape[0], -1, 4).astype(np.uint16)
    hi = (p >> 2).astype(np.uint8)
    lo = ((p[..., 0] & 3) | (p[..., 1] & 3) << 2 | (p[..., 2] & 3) << 4 | (p[..., 3] & 3) << 6).astype(np.uint8)
    return np.concatenate([hi, lo[..., None]], -1).tobytes()


def mipi_raw12(raw):
    """MIPI CSI-2 RAW12: 2 px -> 3 bytes. Bytes 0..1 = P[11:4], byte 2 = P1[3:0]<<4 | P0[3:0]."""
    p = raw.reshape(raw.shape[0], -1, 2).astype(np.uint16)
    hi = (p >> 4).astype(np.uint8)
    lo = ((p[..., 1] & 15) << 4 | (p[..., 0] & 15)).astype(np.uint8)
    return np.concatenate([hi, lo[..., None]], -1).tobytes()


def main():
    os.makedirs(OUT, exist_ok=True)
    img = scene()
    files = {}
    sz = f"{W}x{H}"

    # YUV 8-bit, BT.601 full range (matches the viewer's current decoder)
    for f in ["nv12", "nv21", "nv16", "nv61", "yuyv", "uyvy", "i420", "yv12", "yuv422p", "yvu422p"]:
        files[f"yuv/{f}_{sz}_bt601_full.yuv"] = yuv_bytes(f, img)
    # YUV range / matrix variants
    files[f"yuv/nv12_{sz}_bt709_limited.yuv"] = yuv_bytes("nv12", img, matrix="bt709", full=False)
    files[f"yuv/nv12_{sz}_bt601_limited.yuv"] = yuv_bytes("nv12", img, full=False)
    # High bit depth YUV in 16-bit words, LSB aligned
    files[f"yuv/yuv420p10le_{sz}_bt601_full.yuv"] = yuv_bytes("i420", img, 10, "<")
    files[f"yuv/yuv420p10be_{sz}_bt601_full.yuv"] = yuv_bytes("i420", img, 10, ">")
    files[f"yuv/yuv422p12le_{sz}_bt601_full.yuv"] = yuv_bytes("yuv422p", img, 12, "<")
    files[f"yuv/nv12_10bit_le_{sz}_bt601_full.yuv"] = yuv_bytes("nv12", img, 10, "<")
    # P010: 10-bit MSB aligned (not supported yet, review item #7)
    files[f"yuv/p010_{sz}_bt709_limited.yuv"] = yuv_bytes("p010", img, 10, "<", msb=True, matrix="bt709", full=False)
    # Multi-frame: 5 NV12 frames, bars shift right 16 px per frame
    files[f"yuv/nv12_{sz}_5frames_bt601_full.yuv"] = b"".join(
        yuv_bytes("nv12", scene(shift=16 * i)) for i in range(5))
    # Odd size (review item #14) and non-16-aligned size
    files["yuv/i420_321x241_bt601_full.yuv"] = None  # filled below
    files["yuv/nv12_322x242_bt601_full.yuv"] = yuv_bytes("nv12", scene(322, 242))
    # Row stride padding: 640 px wide, 704-byte rows on Y and UV
    y = yuv_bytes("nv12", img)
    ypl, uvpl = np.frombuffer(y[: W * H], np.uint8).reshape(H, W), np.frombuffer(y[W * H:], np.uint8).reshape(H // 2, W)
    pad = lambda a: np.pad(a, ((0, 0), (0, 64)), constant_values=0x55).tobytes()
    files[f"yuv/nv12_{sz}_stride704_bt601_full.yuv"] = pad(ypl) + pad(uvpl)
    # 256-byte header before an NV12 frame (use offset 256)
    files[f"yuv/nv12_{sz}_offset256_bt601_full.yuv"] = bytes([0xAB]) * 256 + y

    # Odd I420: chroma planes are ceil(w/2) x ceil(h/2)
    oi = scene(322, 242)[:241, :321]
    yo, uo, vo = rgb_to_yuv(oi)
    pe = np.pad(np.stack([uo, vo], -1), ((0, 1), (0, 1), (0, 0)), mode="edge")
    files["yuv/i420_321x241_bt601_full.yuv"] = (qy(yo, 8, True).tobytes() + qc(sub(pe[..., 0], 2, 2), 8, True).tobytes()
                                                + qc(sub(pe[..., 1], 2, 2), 8, True).tobytes())

    # Gray
    gray = img @ np.array([0.299, 0.587, 0.114])
    files[f"gray/gray8_{sz}.raw"] = q(gray, 8).tobytes()
    files[f"gray/gray16_10bit_le_{sz}.raw"] = q(gray, 10).astype("<u2").tobytes()  # not supported yet
    # Diff pair: B = A with a 64x64 square at (288,208) raised by 80
    a = q(gray, 8)
    b = a.copy()
    b[208:272, 288:352] = np.clip(b[208:272, 288:352].astype(int) + 80, 0, 255)
    files[f"gray/diff_a_gray8_{sz}.raw"] = a.tobytes()
    files[f"gray/diff_b_gray8_{sz}.raw"] = b.tobytes()

    # RGB
    for order, name in [("rgb", "rgb24"), ("bgr", "bgr24"), ("rgba", "rgba32"),
                        ("bgra", "bgra32"), ("argb", "argb32"), ("abgr", "abgr32")]:
        files[f"rgb/{name}_{sz}.rgb"] = rgb_bytes(order, img)
    files[f"rgb/bgrx_alpha0_bgra32_{sz}.rgb"] = rgb_bytes("bgra", img, alpha=0)  # review item #5

    # Bayer
    for pat in ["rggb", "bggr", "grbg", "gbrg"]:
        files[f"bayer/bayer8_{pat}_{sz}.raw"] = mosaic(img, pat, 8).astype(np.uint8).tobytes()
    for bits in (10, 12, 16):
        files[f"bayer/bayer16_rggb_{bits}bit_le_{sz}.raw"] = mosaic(img, "rggb", bits).astype("<u2").tobytes()
    files[f"bayer/bayer16_rggb_12bit_be_{sz}.raw"] = mosaic(img, "rggb", 12).astype(">u2").tobytes()
    files[f"bayer/bayer16_rggb_12bit_msb_le_{sz}.raw"] = (mosaic(img, "rggb", 12) << 4).astype("<u2").tobytes()
    files[f"bayer/mipi_raw10_rggb_{sz}.raw"] = mipi_raw10(mosaic(img, "rggb", 10))
    files[f"bayer/mipi_raw10_bggr_{sz}.raw"] = mipi_raw10(mosaic(img, "bggr", 10))
    files[f"bayer/mipi_raw12_rggb_{sz}.raw"] = mipi_raw12(mosaic(img, "rggb", 12))

    for name, data in files.items():
        path = os.path.join(OUT, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        print(f"{len(data):>9}  {name}")

    try:
        from PIL import Image
        Image.fromarray(q(img, 8)).save(os.path.join(OUT, "reference.png"))
        Image.fromarray(q(gray, 8)).save(os.path.join(OUT, "reference_gray.png"))
    except ImportError:
        print("Pillow not installed: skipped reference PNGs")


if __name__ == "__main__":
    main()
