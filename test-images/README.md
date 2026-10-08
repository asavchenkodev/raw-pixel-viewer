# Test images

Raw files for checking the viewer's decoders. All are rendered from one 640x480 scene, so every file should look like `reference.png` (or `reference_gray.png` for gray). Regenerate with `python3 make_test_images.py` (numpy, plus Pillow for the PNGs).

## Scene

| Rows | Content |
|---|---|
| 0–239 | 8 color bars at 100%, 80 px each: white, yellow, cyan, green, magenta, red, blue, black |
| 240–299 | gray ramp, 0 at x=0 to 255 at x=639 |
| 300–359 / 360–419 / 420–479 | red / green / blue ramps |
| top-left 16x16 | 1 px black/white checkerboard (white at odd x+y), for orientation and pixel-grid checks |

Pixel probe points: bar centers at x = 40, 120, 200 … 600, y = 120.

## Expected 8-bit codes at the bar centers

| Bar | RGB | Y U V (BT.601 full) | Y U V (BT.709 limited) |
|---|---|---|---|
| white | 255 255 255 | 255 128 128 | 235 128 128 |
| yellow | 255 255 0 | 226 0 149 | 219 16 138 |
| cyan | 0 255 255 | 179 171 0 | 188 154 16 |
| green | 0 255 0 | 150 44 21 | 173 42 26 |
| magenta | 255 0 255 | 105 212 235 | 78 214 230 |
| red | 255 0 0 | 76 85 255 | 63 102 240 |
| blue | 0 0 255 | 29 255 107 | 32 240 118 |
| black | 0 0 0 | 0 128 128 | 16 128 128 |

Higher bit depths scale the same values (full range: ×(2ⁿ−1)/255; limited: ×2ⁿ⁻⁸, so 10-bit limited white Y = 940, black = 64). Bayer files hold the scene's R/G/B sample at each CFA site, so a 12-bit bar of white reads 4095 at every site, and red reads 4095 / 0 / 0 / 0 on an RGGB quad.

## Files and the settings they need

Filenames carry the size and format; the viewer's filename hints pick up most of them.

**YUV 8-bit, BT.601 full range** (`yuv/`): nv12, nv21, nv16, nv61, yuyv, uyvy, i420, yv12, yuv422p, yvu422p.

**YUV variants** (`yuv/`):
- `nv12_640x480_bt601_limited`, `nv12_640x480_bt709_limited`: limited range. Today they look washed out (review #6); use them to check a future Range control.
- `yuv420p10le` / `yuv420p10be` (I420, 10-bit in 16-bit words, LSB aligned), `yuv422p12le`, `nv12_10bit_le`.
- `p010_640x480_bt709_limited`: 10-bit MSB aligned, BT.709 limited. Not supported yet (review #7).
- `nv12_640x480_5frames`: 5 frames, bars shifted right 16 px per frame. Frame n is at offset n × 460800.
- `i420_321x241` (odd size, chroma planes 161x121) and `nv12_322x242` (not a multiple of 16).
- `nv12_640x480_stride704`: 704-byte rows on both planes, padding bytes are 0x55. Set Y and UV stride to 704.
- `nv12_640x480_offset256`: a 256-byte header of 0xAB first. Set offset to 256.

**Gray** (`gray/`): `gray8`, `gray16_10bit_le` (not supported yet), and a diff pair `diff_a` / `diff_b`: B has a 64x64 square at (288,208) brightened by 80, so Diff should show exactly 80 there and 0 everywhere else.

**RGB** (`rgb/`): rgb24, bgr24, rgba32, bgra32, argb32, abgr32 with alpha 255, and `bgrx_alpha0_bgra32` with the 4th byte 0 (a BGRX dump, review #5: currently renders transparent).

**Bayer** (`bayer/`):
- `bayer8_{rggb,bggr,grbg,gbrg}`: one per CFA pattern. Choosing the wrong pattern swaps red/blue or turns bars green/magenta.
- `bayer16_rggb_{10,12,16}bit_le`: LSB aligned 16-bit words. Set the bit depth to match (the `bayer16` name currently gets hinted as Bayer 8-bit, review #11).
- `bayer16_rggb_12bit_be`: big-endian words.
- `bayer16_rggb_12bit_msb_le`: 12-bit values shifted left by 4 (MSB aligned). Not supported yet.
- `mipi_raw10_{rggb,bggr}`, `mipi_raw12_rggb`: packed exactly per MIPI CSI-2 (RAW10: bytes 0..3 = P[9:2], byte 4 = P0[1:0] | P1[1:0]<<2 | P2<<4 | P3<<6; RAW12: bytes 0..1 = P[11:4], byte 2 = P1[3:0]<<4 | P0[3:0]). The viewer's MIPI unpacking is known to be off (review #3), which shows up as wrong low bits in the pixel readout.

Bayer data is the display-referred scene sampled through the CFA, so it should look right with "treat as linear" off.
