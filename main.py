#!/usr/bin/env python3
"""Cutest Cat Picture Showdown - entry program.

Draws, with pure Python stdlib only (no Pillow, no numpy, no network),
a warm vector-style picture of a ginger kitten mid-yawn, peeking out of
a cardboard box, and writes it to /output/entry.png (1024x1024, < 1 MiB).

How it works:
  1. A soft base scene is rasterised at 512x512 with 2x2 supersampling
     per pixel (analytic shape tests, painter's algorithm).
  2. The base is upscaled to 1024x1024 with bilinear interpolation.
  3. Crisp face details (eyes, nose, open-mouth yawn, whiskers, bow)
     are drawn directly at 1024x1024 so they stay sharp.
  4. The result is encoded as a PNG with zlib (stdlib only).

Deterministic: no randomness, no clock, no network. Two runs produce
byte-identical output.
"""

import math
import os
import struct
import sys
import zlib

W = 512          # base canvas size
H = 512
OUT = 1024       # final image size


# ---------------------------------------------------------------- PNG encode
def _chunk(kind, data):
    out = bytearray()
    out += struct.pack(">I", len(data))
    out += kind
    out += data
    out += struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return bytes(out)


def write_png(path, rgb, w, h):
    """rgb: bytes, 3 bytes per pixel, row-major. Filter 0 per scanline."""
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]
    png = bytearray(b"\x89PNG\r\n\x1a\n")
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png += _chunk(b"IHDR", ihdr)
    png += _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
    png += _chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(bytes(png))


# ---------------------------------------------------------------- canvas
class Canvas:
    """Float RGB buffer, painter's algorithm, 2x2 supersampled coverage."""

    def __init__(self, w, h):
        self.w = w
        self.h = h
        n = w * h
        self.r = [0.0] * n
        self.g = [0.0] * n
        self.b = [0.0] * n

    def fill_vertical_gradient(self, top, bottom):
        """top/bottom: (r,g,b) 0..255. Colour depends on y only."""
        w, h = self.w, self.h
        R, G, B = self.r, self.g, self.b
        tr, tg, tb = top
        br, bg, bb = bottom
        for y in range(h):
            t = y / (h - 1)
            rr = tr + (br - tr) * t
            gg = tg + (bg - tg) * t
            bb2 = tb + (bb - tb) * t
            base = y * w
            for x in range(w):
                i = base + x
                R[i] = rr
                G[i] = gg
                B[i] = bb2

    def _blend_pixel(self, i, cr, cg, cb, a):
        if a <= 0.0:
            return
        if a >= 1.0:
            self.r[i] = cr
            self.g[i] = cg
            self.b[i] = cb
            return
        inv = 1.0 - a
        self.r[i] = cr * a + self.r[i] * inv
        self.g[i] = cg * a + self.g[i] * inv
        self.b[i] = cb * a + self.b[i] * inv

    def ellipse(self, cx, cy, rx, ry, color, alpha=1.0):
        """Filled ellipse with 2x2 supersampled edges."""
        w, h = self.w, self.h
        cr, cg, cb = color
        x0 = max(0, int(cx - rx) - 1)
        x1 = min(w - 1, int(cx + rx) + 1)
        y0 = max(0, int(cy - ry) - 1)
        y1 = min(h - 1, int(cy + ry) + 1)
        irx = 1.0 / rx
        iry = 1.0 / ry
        R, G, B = self.r, self.g, self.b
        for y in range(y0, y1 + 1):
            row = y * w
            for x in range(x0, x1 + 1):
                cov = 0
                for ox, oy in ((0.25, 0.25), (0.75, 0.25),
                               (0.25, 0.75), (0.75, 0.75)):
                    dx = (x + ox - cx) * irx
                    dy = (y + oy - cy) * iry
                    if dx * dx + dy * dy <= 1.0:
                        cov += 1
                if cov:
                    a = alpha * cov * 0.25
                    i = row + x
                    if a >= 1.0:
                        R[i] = cr
                        G[i] = cg
                        B[i] = cb
                    else:
                        inv = 1.0 - a
                        R[i] = cr * a + R[i] * inv
                        G[i] = cg * a + G[i] * inv
                        B[i] = cb * a + B[i] * inv

    def circle(self, cx, cy, r, color, alpha=1.0):
        self.ellipse(cx, cy, r, r, color, alpha)

    def rect(self, x0, y0, x1, y1, color, alpha=1.0):
        w, h = self.w, self.h
        cr, cg, cb = color
        ix0 = max(0, int(x0))
        ix1 = min(w - 1, int(x1))
        iy0 = max(0, int(y0))
        iy1 = min(h - 1, int(y1))
        R, G, B = self.r, self.g, self.b
        for y in range(iy0, iy1 + 1):
            row = y * w
            for x in range(ix0, ix1 + 1):
                i = row + x
                if alpha >= 1.0:
                    R[i] = cr
                    G[i] = cg
                    B[i] = cb
                else:
                    inv = 1.0 - alpha
                    R[i] = cr * alpha + R[i] * inv
                    G[i] = cg * alpha + G[i] * inv
                    B[i] = cb * alpha + B[i] * inv

    def rrect(self, x0, y0, x1, y1, rad, color, alpha=1.0):
        """Rounded rectangle, 2x2 supersampled edges."""
        w, h = self.w, self.h
        cr, cg, cb = color
        ix0 = max(0, int(x0) - 1)
        ix1 = min(w - 1, int(x1) + 1)
        iy0 = max(0, int(y0) - 1)
        iy1 = min(h - 1, int(y1) + 1)
        R, G, B = self.r, self.g, self.b
        cx0, cx1 = x0 + rad, x1 - rad
        cy0, cy1 = y0 + rad, y1 - rad

        def inside(px, py):
            if cx0 <= px <= cx1 and y0 <= py <= y1:
                return True
            if cy0 <= py <= cy1 and x0 <= px <= x1:
                return True
            qx = cx0 if px < cx0 else (cx1 if px > cx1 else px)
            qy = cy0 if py < cy0 else (cy1 if py > cy1 else py)
            dx = px - qx
            dy = py - qy
            return dx * dx + dy * dy <= rad * rad

        for y in range(iy0, iy1 + 1):
            row = y * w
            for x in range(ix0, ix1 + 1):
                cov = 0
                for ox, oy in ((0.25, 0.25), (0.75, 0.25),
                               (0.25, 0.75), (0.75, 0.75)):
                    if inside(x + ox, y + oy):
                        cov += 1
                if cov:
                    a = alpha * cov * 0.25
                    i = row + x
                    if a >= 1.0:
                        R[i] = cr
                        G[i] = cg
                        B[i] = cb
                    else:
                        inv = 1.0 - a
                        R[i] = cr * a + R[i] * inv
                        G[i] = cg * a + G[i] * inv
                        B[i] = cb * a + B[i] * inv

    def poly(self, pts, color, alpha=1.0):
        """Filled polygon (convex or concave), ray-casting, 2x2 AA."""
        w, h = self.w, self.h
        cr, cg, cb = color
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0 = max(0, int(min(xs)) - 1)
        x1 = min(w - 1, int(max(xs)) + 1)
        y0 = max(0, int(min(ys)) - 1)
        y1 = min(h - 1, int(max(ys)) + 1)
        n = len(pts)
        R, G, B = self.r, self.g, self.b

        def inside(px, py):
            c = False
            j = n - 1
            for i in range(n):
                xi, yi = pts[i]
                xj, yj = pts[j]
                if ((yi > py) != (yj > py)) and \
                        (px < (xj - xi) * (py - yi) / (yj - yi) + xi):
                    c = not c
                j = i
            return c

        for y in range(y0, y1 + 1):
            row = y * w
            for x in range(x0, x1 + 1):
                cov = 0
                for ox, oy in ((0.25, 0.25), (0.75, 0.25),
                               (0.25, 0.75), (0.75, 0.75)):
                    if inside(x + ox, y + oy):
                        cov += 1
                if cov:
                    a = alpha * cov * 0.25
                    i = row + x
                    if a >= 1.0:
                        R[i] = cr
                        G[i] = cg
                        B[i] = cb
                    else:
                        inv = 1.0 - a
                        R[i] = cr * a + R[i] * inv
                        G[i] = cg * a + G[i] * inv
                        B[i] = cb * a + B[i] * inv

    def radial_glow(self, cx, cy, r, color, alpha_max):
        """Soft radial glow, alpha falls off quadratically to the edge."""
        w, h = self.w, self.h
        cr, cg, cb = color
        x0 = max(0, int(cx - r))
        x1 = min(w - 1, int(cx + r))
        y0 = max(0, int(cy - r))
        y1 = min(h - 1, int(cy + r))
        R, G, B = self.r, self.g, self.b
        for y in range(y0, y1 + 1):
            row = y * w
            dy = (y + 0.5 - cy) / r
            for x in range(x0, x1 + 1):
                dx = (x + 0.5 - cx) / r
                d2 = dx * dx + dy * dy
                if d2 < 1.0:
                    d = 1.0 - d2
                    a = alpha_max * d * d
                    i = row + x
                    inv = 1.0 - a
                    R[i] = cr * a + R[i] * inv
                    G[i] = cg * a + G[i] * inv
                    B[i] = cb * a + B[i] * inv

    def to_bytes(self):
        """Clamp to 0..255 bytes, row-major RGB."""
        out = bytearray()
        R, G, B = self.r, self.g, self.b
        for i in range(len(R)):
            r = R[i]
            g = G[i]
            b = B[i]
            out.append(0 if r < 0 else (255 if r > 255 else int(r + 0.5)))
            out.append(0 if g < 0 else (255 if g > 255 else int(g + 0.5)))
            out.append(0 if b < 0 else (255 if b > 255 else int(b + 0.5)))
        return bytes(out)


# ---------------------------------------------------------------- palette
CREAM_TOP = (253, 235, 215)
CREAM_BOTTOM = (247, 217, 176)
SUN = (255, 233, 168)
FLOOR = (238, 199, 158)
RUG = (232, 168, 124)
BOX_DARK = (138, 90, 51)      # inside of the box
KRAFT = (201, 143, 90)        # cardboard front
KRAFT_DARK = (178, 118, 66)   # flaps / tape
GINGER = (242, 166, 94)       # kitten fur
GINGER_DARK = (222, 138, 62)  # stripes / tail rings
FUR_LIGHT = (247, 196, 137)   # face
CREAM_FUR = (251, 227, 192)   # paws / chest
PINK_INNER = (242, 160, 160)  # inner ear
PINK_NOSE = (232, 122, 138)
PINK_TONGUE = (242, 138, 149)
PINK_BLUSH = (242, 160, 168)
BOW_RED = (217, 79, 79)
EYE_AMBER = (201, 122, 46)
EYE_DARK = (46, 31, 20)
MOUTH_DARK = (122, 59, 59)
WHISKER = (107, 74, 47)


def draw_base(cv):
    """The soft base scene at 512x512. Painter's order, back to front."""
    # Warm morning background.
    cv.fill_vertical_gradient(CREAM_TOP, CREAM_BOTTOM)
    # Sun glow, top right.
    cv.radial_glow(400, 88, 150, SUN, 0.55)
    cv.radial_glow(400, 88, 70, (255, 244, 200), 0.5)
    # A few soft pastel bokeh dots, low key.
    cv.circle(84, 120, 16, (255, 200, 190), 0.35)
    cv.circle(452, 210, 12, (255, 220, 170), 0.35)
    cv.circle(60, 300, 10, (255, 190, 200), 0.30)
    cv.circle(470, 330, 9, (200, 225, 255), 0.28)
    # Floor band.
    cv.rect(0, 400, W - 1, H - 1, FLOOR)
    # Soft rug under the box.
    cv.ellipse(256, 452, 192, 26, RUG, 0.55)
    cv.ellipse(256, 448, 150, 18, (240, 190, 150), 0.45)
    # Soft shadow under the box.
    cv.ellipse(256, 474, 165, 14, (120, 70, 35), 0.18)

    # ---- cardboard box, back interior
    cv.rect(96, 300, 416, 470, BOX_DARK)
    # Open flaps, leaning outward.
    cv.poly([(96, 312), (58, 248), (108, 232), (142, 302)], KRAFT_DARK)
    cv.poly([(416, 312), (454, 248), (404, 232), (370, 302)], KRAFT_DARK)

    # ---- kitten tail, curling up on the right of the box
    # Points along a gentle S-curve; overlapping circles make the band.
    tail_pts = []
    for t in range(21):
        s = t / 20.0
        # quadratic bezier: start (404, 440) -> ctrl (478, 380) -> end (446, 286)
        x = (1 - s) * (1 - s) * 404 + 2 * (1 - s) * s * 478 + s * s * 446
        y = (1 - s) * (1 - s) * 440 + 2 * (1 - s) * s * 380 + s * s * 286
        tail_pts.append((x, y))
    for i, (x, y) in enumerate(tail_pts):
        col = GINGER_DARK if (i // 3) % 2 == 0 else GINGER
        cv.circle(x, y, 15, col)

    # ---- kitten body inside the box (kept fully behind the box front)
    cv.ellipse(256, 405, 106, 70, GINGER)

    # ---- head
    cv.circle(256, 262, 102, FUR_LIGHT)
    # Ears (outer ginger triangles, pink inner).
    cv.poly([(168, 215), (148, 132), (232, 178)], GINGER)
    cv.poly([(344, 215), (364, 132), (280, 178)], GINGER)
    cv.poly([(176, 206), (164, 152), (222, 182)], PINK_INNER)
    cv.poly([(336, 206), (348, 152), (290, 182)], PINK_INNER)
    # Forehead stripes.
    cv.ellipse(232, 182, 7, 17, GINGER_DARK, 0.75)
    cv.ellipse(256, 174, 7, 19, GINGER_DARK, 0.75)
    cv.ellipse(280, 182, 7, 17, GINGER_DARK, 0.75)
    # Cheek fur tufts.
    cv.ellipse(168, 300, 22, 12, FUR_LIGHT)
    cv.ellipse(344, 300, 22, 12, FUR_LIGHT)

    # ---- box front (covers the kitten's lower body)
    cv.rrect(96, 348, 416, 478, 10, KRAFT)
    # Tape strip down the middle of the box front.
    cv.rect(246, 348, 266, 478, KRAFT_DARK, 0.8)
    # Top edge highlight and bottom shade on the box front.
    cv.rect(96, 348, 416, 354, (222, 168, 116), 0.9)
    cv.rect(96, 466, 416, 478, (160, 104, 56), 0.55)
    # Paws draped over the box's top edge.
    cv.ellipse(190, 352, 34, 20, CREAM_FUR)
    cv.ellipse(322, 352, 34, 20, CREAM_FUR)


def upscale_bilinear(rgb, w, h, out_w, out_h):
    """Bilinear upscale of RGB bytes. Pure Python, row-wise passes."""
    # Horizontal pass: w -> out_w, keep height h.
    tmp = bytearray(out_w * h * 3)
    x_ratio = (w - 1) / (out_w - 1)
    for y in range(h):
        src_row = y * w * 3
        dst_row = y * out_w * 3
        for ox in range(out_w):
            sx = ox * x_ratio
            x0 = int(sx)
            x1 = x0 + 1 if x0 + 1 < w else x0
            fx = sx - x0
            s0 = src_row + x0 * 3
            s1 = src_row + x1 * 3
            d = dst_row + ox * 3
            for c in range(3):
                tmp[d + c] = int(rgb[s0 + c] * (1.0 - fx) +
                                 rgb[s1 + c] * fx + 0.5)
    # Vertical pass: h -> out_h.
    out = bytearray(out_w * out_h * 3)
    y_ratio = (h - 1) / (out_h - 1)
    for oy in range(out_h):
        sy = oy * y_ratio
        y0 = int(sy)
        y1 = y0 + 1 if y0 + 1 < h else y0
        fy = sy - y0
        s0 = y0 * out_w * 3
        s1 = y1 * out_w * 3
        d = oy * out_w * 3
        for i in range(out_w * 3):
            out[d + i] = int(tmp[s0 + i] * (1.0 - fy) +
                             tmp[s1 + i] * fy + 0.5)
    return bytes(out)


# ------------------------------------------------------- full-res details
class HiRes:
    """Draw crisp details straight onto the 1024x1024 RGB bytearray."""

    def __init__(self, buf, w):
        self.buf = buf
        self.w = w

    def blend(self, x, y, color, a):
        if a <= 0.0:
            return
        if x < 0 or y < 0 or x >= self.w or y >= self.w:
            return
        i = (y * self.w + x) * 3
        b = self.buf
        if a >= 1.0:
            b[i], b[i + 1], b[i + 2] = color
            return
        inv = 1.0 - a
        b[i] = int(color[0] * a + b[i] * inv + 0.5)
        b[i + 1] = int(color[1] * a + b[i + 1] * inv + 0.5)
        b[i + 2] = int(color[2] * a + b[i + 2] * inv + 0.5)

    def disc(self, cx, cy, r, color, alpha=1.0):
        """Filled disc with a 1px soft edge."""
        x0 = int(cx - r - 1)
        x1 = int(cx + r + 1)
        y0 = int(cy - r - 1)
        y1 = int(cy + r + 1)
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                dx = x + 0.5 - cx
                dy = y + 0.5 - cy
                d = math.sqrt(dx * dx + dy * dy)
                if d <= r:
                    self.blend(x, y, color, alpha)
                elif d <= r + 1:
                    self.blend(x, y, color, alpha * (r + 1 - d))

    def ellipse(self, cx, cy, rx, ry, color, alpha=1.0):
        x0 = int(cx - rx - 1)
        x1 = int(cx + rx + 1)
        y0 = int(cy - ry - 1)
        y1 = int(cy + ry + 1)
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                dx = (x + 0.5 - cx) / rx
                dy = (y + 0.5 - cy) / ry
                if dx * dx + dy * dy <= 1.0:
                    self.blend(x, y, color, alpha)

    def line(self, x0, y0, x1, y1, color, alpha=1.0, width=2):
        """Thin anti-aliased-ish line (Bresenham + soft neighbours)."""
        dx = x1 - x0
        dy = y1 - y0
        steps = int(max(abs(dx), abs(dy))) + 1
        for s in range(steps + 1):
            t = s / steps
            x = int(x0 + dx * t + 0.5)
            y = int(y0 + dy * t + 0.5)
            self.blend(x, y, color, alpha)
            if width >= 2:
                self.blend(x, y + 1, color, alpha * 0.5)
                self.blend(x + 1, y, color, alpha * 0.5)

    def tri(self, pts, color, alpha=1.0):
        """Filled triangle, scanline fill."""
        (ax, ay), (bx, by), (cx, cy) = pts
        y0 = int(min(ay, by, cy))
        y1 = int(max(ay, by, cy))
        for y in range(y0, y1 + 1):
            xs = []
            for (px, py), (qx, qy) in (((ax, ay), (bx, by)),
                                       ((bx, by), (cx, cy)),
                                       ((cx, cy), (ax, ay))):
                if py == qy:
                    continue
                if (py <= y < qy) or (qy <= y < py):
                    xs.append(px + (y - py) * (qx - px) / (qy - py))
            if len(xs) >= 2:
                for x in range(int(min(xs)), int(max(xs)) + 1):
                    self.blend(x, y, color, alpha)


def draw_face(hr):
    """Eyes, nose, mid-yawn mouth, blush, whiskers, bow - at 1024x1024."""
    # Blush, soft pink, under the eyes.
    hr.disc(372, 636, 38, PINK_BLUSH, 0.45)
    hr.disc(652, 636, 38, PINK_BLUSH, 0.45)

    # Eyes: big amber irises, dark pupils, double sparkle highlights.
    for ecx in (410, 614):
        hr.disc(ecx, 500, 56, EYE_AMBER)
        hr.disc(ecx, 500, 30, EYE_DARK)
        hr.disc(ecx - 16, 482, 15, (255, 255, 255), 0.95)
        hr.disc(ecx + 14, 516, 7, (255, 255, 255), 0.9)
    # Tiny eyelash flicks on the outer corners.
    hr.line(352, 470, 336, 452, EYE_DARK, 0.8)
    hr.line(672, 470, 688, 452, EYE_DARK, 0.8)

    # Nose: small rounded pink triangle.
    hr.tri([(482, 576), (542, 576), (512, 612)], PINK_NOSE)
    hr.disc(512, 578, 8, (255, 200, 205), 0.6)

    # Mid-yawn: open mouth, dark inside, pink tongue peeking out.
    hr.ellipse(512, 652, 38, 48, MOUTH_DARK)
    hr.ellipse(512, 672, 24, 28, PINK_TONGUE)
    hr.ellipse(512, 652, 38, 48, MOUTH_DARK, 0.0)  # no-op, keeps order clear

    # Whiskers: three per side, fanning out from the muzzle.
    for (x0, y0, x1, y1) in (
            (468, 606, 330, 560), (466, 622, 322, 622), (468, 638, 336, 686),
            (556, 606, 694, 560), (558, 622, 702, 622), (556, 638, 688, 686)):
        hr.line(x0, y0, x1, y1, WHISKER, 0.55)

    # Toe lines on the paws draped over the box edge.
    for px in (380, 644):
        hr.line(px - 14, 700, px - 14, 716, KRAFT_DARK, 0.5)
        hr.line(px + 14, 700, px + 14, 716, KRAFT_DARK, 0.5)

    # Little red bow on the left ear.
    bx, by = 330, 300
    hr.tri([(bx, by), (bx - 52, by - 30), (bx - 52, by + 30)], BOW_RED)
    hr.tri([(bx, by), (bx + 52, by - 30), (bx + 52, by + 30)], BOW_RED)
    hr.disc(bx, by, 13, (190, 55, 55))
    hr.disc(bx - 4, by - 4, 4, (255, 150, 150), 0.8)

    # (No vignette: keep the corners clean and warm.)


def main():
    cv = Canvas(W, H)
    draw_base(cv)
    small = cv.to_bytes()
    big = bytearray(upscale_bilinear(small, W, H, OUT, OUT))
    hr = HiRes(big, OUT)
    draw_face(hr)
    outdir = os.environ.get("OUTPUT_DIR")
    if not outdir:
        outdir = "/output"
        try:
            os.makedirs(outdir, exist_ok=True)
            probe = os.path.join(outdir, ".wtest")
            with open(probe, "wb") as f:
                f.write(b"")
            os.remove(probe)
        except OSError:
            outdir = "output"
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "entry.png")
    write_png(path, bytes(big), OUT, OUT)
    print("wrote", path, os.path.getsize(path), "bytes")


if __name__ == "__main__":
    main()
