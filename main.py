#!/usr/bin/env python3
"""Night Shift Operator - retro-futuristic mission patch.

Pure stdlib, deterministic. Draws a 1024x1024 PNG emblem:
a ringed circular patch, striped retro sun, robot operator head
with a glowing visor, orbit ring, and chunky block lettering.
Rendered at 2x and box-downsampled for clean edges.
"""
import math
import os
import struct
import zlib

SS = 2                      # supersample factor
W = H = 1024
SW, SH = W * SS, H * SS

# Palette: deep navy field, cream, hot orange, retro pink, cyan glow.
NAVY = (11, 16, 38)
FIELD = (16, 24, 54)
CREAM = (246, 234, 205)
ORANGE = (244, 114, 32)
AMBER = (251, 176, 52)
PINK = (232, 72, 110)
TEAL = (18, 128, 140)
CYAN = (94, 234, 235)
INK = (8, 12, 30)
RED = (220, 48, 56)


class Canvas:
    def __init__(self, w, h, bg):
        self.w, self.h = w, h
        self.px = bytearray(bytes(bg) * (w * h))
        self.clip = None          # (cx, cy, r) in supersampled coords

    def span(self, y, x0, x1, color):
        if y < 0 or y >= self.h:
            return
        if self.clip is not None:
            cx, cy, r = self.clip
            dy = y - cy
            if abs(dy) > r:
                return
            half = int(math.sqrt(r * r - dy * dy))
            x0 = max(x0, cx - half)
            x1 = min(x1, cx + half)
        x0 = max(0, x0)
        x1 = min(self.w - 1, x1)
        if x1 < x0:
            return
        row = (y * self.w + x0) * 3
        n = x1 - x0 + 1
        self.px[row:row + 3 * n] = bytes(color) * n

    def rect(self, x, y, w, h, color):
        for yy in range(y, y + h):
            self.span(yy, x, x + w - 1, color)

    def circle(self, cx, cy, r, color):
        for yy in range(cy - r, cy + r + 1):
            dy = yy - cy
            half = int(math.sqrt(max(0, r * r - dy * dy)))
            self.span(yy, cx - half, cx + half, color)

    def ring(self, cx, cy, r_out, r_in, color):
        for yy in range(cy - r_out, cy + r_out + 1):
            dy = yy - cy
            ho = int(math.sqrt(max(0, r_out * r_out - dy * dy)))
            if abs(dy) < r_in:
                hi = int(math.sqrt(r_in * r_in - dy * dy))
                self.span(yy, cx - ho, cx - hi - 1, color)
                self.span(yy, cx + hi + 1, cx + ho, color)
            else:
                self.span(yy, cx - ho, cx + ho, color)

    def rounded_rect(self, x, y, w, h, rad, color):
        for yy in range(y, y + h):
            if yy < y + rad:
                dy = (y + rad) - yy
                inset = rad - int(math.sqrt(max(0, rad * rad - dy * dy)))
            elif yy >= y + h - rad:
                dy = yy - (y + h - rad - 1)
                inset = rad - int(math.sqrt(max(0, rad * rad - dy * dy)))
            else:
                inset = 0
            self.span(yy, x + inset, x + w - 1 - inset, color)

    def polygon(self, pts, color):
        ys = [p[1] for p in pts]
        for yy in range(min(ys), max(ys) + 1):
            nodes = []
            for i in range(len(pts)):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % len(pts)]
                if (y0 <= yy < y1) or (y1 <= yy < y0):
                    nodes.append(x0 + (yy - y0) * (x1 - x0) / (y1 - y0))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.span(yy, int(nodes[i]), int(nodes[i + 1]), color)

    def thick_line(self, x0, y0, x1, y1, width, color):
        steps = max(2, int(math.hypot(x1 - x0, y1 - y0)))
        r = max(1, width // 2)
        for i in range(steps + 1):
            t = i / steps
            self.circle(int(x0 + (x1 - x0) * t), int(y0 + (y1 - y0) * t), r, color)

    def star4(self, cx, cy, r, color):
        # Four-point sparkle star.
        pts = []
        for i in range(8):
            ang = math.pi / 2 * (i / 2) - math.pi / 2
            rad = r if i % 2 == 0 else r * 0.22
            pts.append((int(cx + rad * math.cos(ang)), int(cy + rad * math.sin(ang))))
        self.polygon(pts, color)


def S(v):
    """Scale a design coordinate to supersampled space."""
    return int(round(v * SS))


# 5x7 block font, only the glyphs this patch needs.
FONT = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    " ": ("00000",) * 7,
}


def draw_text(cv, text, cx, y, scale, color, tracking=3):
    """Centered block text; scale/tracking in design units."""
    cell = scale
    adv = 5 * cell + tracking * SS
    total = adv * len(text) - tracking * SS
    x = S(cx) - total // 2
    for ch in text:
        glyph = FONT[ch]
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit == "1":
                    cv.rect(x + gx * cell, S(y) + gy * cell, cell + S(2), cell, color)
        x += adv


def draw_scene():
    cv = Canvas(SW, SH, NAVY)
    cx, cy = S(512), S(512)

    # --- Patch body: field first, everything inside clipped to it. ---
    cv.circle(cx, cy, S(416), FIELD)
    cv.clip = (cx, cy, S(416))

    # Starfield (fixed pseudo-random scatter, deterministic).
    seed = 57
    for _ in range(150):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        sx = 90 + seed % 844
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        sy = 90 + seed % 700
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        r = 2 + seed % 3
        col = CREAM if seed % 4 else CYAN
        cv.circle(S(sx), S(sy), S(r), col)
    for sx, sy, r in ((196, 330, 20), (838, 300, 16), (788, 668, 18), (228, 640, 14)):
        cv.star4(S(sx), S(sy), S(r), AMBER)

    # Crescent moon, upper left inside the field.
    cv.circle(S(238), S(452), S(44), CREAM)
    cv.circle(S(266), S(438), S(40), FIELD)

    # --- Retro sun: horizontal bands, gaps widening toward the base. ---
    sun_cx, sun_cy, sun_r = 512, 512, 248
    bands = [AMBER, AMBER, ORANGE, ORANGE, PINK, PINK, RED]
    band_h = (2 * sun_r) // len(bands)
    for i, col in enumerate(bands):
        y0 = sun_cy - sun_r + i * band_h
        gap = 0 if i < 2 else (i - 1) * 5
        for yy in range(y0, y0 + band_h - gap):
            dy = yy - sun_cy
            half = int(math.sqrt(max(0, sun_r * sun_r - dy * dy)))
            cv.span(S(yy), S(sun_cx - half), S(sun_cx + half), col)
            cv.span(S(yy) + 1, S(sun_cx - half), S(sun_cx + half), col)

    # --- Horizon grid under the operator. ---
    for i, gy in enumerate(range(742, 816, 34)):
        cv.rect(S(96), S(gy), S(832), S(4), TEAL)
    for gx in range(-4, 5):
        cv.thick_line(S(512 + gx * 46), S(742), S(512 + gx * 130), S(812), S(4), TEAL)

    # --- Shoulders / torso block, widening toward the base. ---
    cv.polygon([(S(356), S(700)), (S(668), S(700)), (S(724), S(812)),
                (S(300), S(812))], TEAL)
    cv.polygon([(S(330), S(756)), (S(694), S(756)), (S(724), S(812)),
                (S(300), S(812))], ORANGE)
    # Chest badge with AI mark.
    cv.circle(S(512), S(736), S(34), CREAM)
    cv.circle(S(512), S(736), S(34), CREAM)
    cv.ring(S(512), S(736), S(34), S(27), INK)
    draw_text(cv, "AI", 512, 724, S(3), INK, tracking=2)

    # --- Robot head: dark outline shell, cream helmet. ---
    cv.rounded_rect(S(330), S(348), S(364), S(352), S(96), INK)
    cv.rounded_rect(S(344), S(362), S(336), S(324), S(84), CREAM)
    # Helmet top stripe.
    cv.rounded_rect(S(452), S(362), S(120), S(44), S(20), ORANGE)
    cv.rect(S(452), S(386), S(120), S(20), ORANGE)

    # Ear discs.
    for ex in (330, 694):
        cv.circle(S(ex), S(548), S(42), INK)
        cv.circle(S(ex), S(548), S(34), ORANGE)
        cv.circle(S(ex), S(548), S(15), AMBER)

    # Antenna with beacon star.
    cv.rect(S(504), S(292), S(16), S(76), CREAM)
    cv.circle(S(512), S(278), S(28), INK)
    cv.star4(S(512), S(278), S(24), AMBER)

    # --- Visor: dark glass, two glowing eyes, scan line. ---
    cv.rounded_rect(S(384), S(438), S(256), S(150), S(64), INK)
    cv.rounded_rect(S(396), S(450), S(232), S(126), S(54), (10, 26, 48))
    for ex in (460, 564):
        cv.rounded_rect(S(ex - 34), S(492), S(68), S(42), S(21), CYAN)
        cv.circle(S(ex), S(513), S(11), INK)
        cv.circle(S(ex - 12), S(503), S(5), CREAM)
    cv.rect(S(420), S(552), S(184), S(7), TEAL)

    # Mouth grille.
    for i in range(5):
        cv.rounded_rect(S(452 + i * 26), S(622), S(13), S(40), S(6), INK)
    # Cheek bolts.
    for bx in (398, 626):
        cv.circle(S(bx), S(640), S(10), ORANGE)

    # --- Orbit ring sweeping around the head, satellite on it. ---
    tilt = math.radians(-18)
    for deg in range(0, 360, 1):
        t = math.radians(deg)
        ex, ey = 392 * math.cos(t), 120 * math.sin(t)
        rx = 512 + ex * math.cos(tilt) - ey * math.sin(tilt)
        ry = 575 + ex * math.sin(tilt) + ey * math.cos(tilt)
        # Back half hides behind the head; front arc sweeps below the grille.
        if math.sin(t) < -0.15 and 330 < rx < 694 and 348 < ry < 700:
            continue
        cv.circle(S(rx), S(ry), S(7), CYAN)
    # Satellite body at upper right of the orbit.
    sat_x, sat_y = 800, 404
    cv.polygon([(S(sat_x - 62), S(sat_y - 14)), (S(sat_x - 20), S(sat_y - 26)),
                (S(sat_x - 20), S(sat_y + 10)), (S(sat_x - 62), S(sat_y + 22))], TEAL)
    cv.polygon([(S(sat_x + 62), S(sat_y - 14)), (S(sat_x + 20), S(sat_y - 26)),
                (S(sat_x + 20), S(sat_y + 10)), (S(sat_x + 62), S(sat_y + 22))], TEAL)
    cv.rounded_rect(S(sat_x - 24), S(sat_y - 30), S(48), S(56), S(10), CREAM)
    cv.circle(S(sat_x), S(sat_y - 2), S(11), RED)

    cv.clip = None

    # --- Patch rings on top of the field edge. ---
    cv.ring(cx, cy, S(478), S(452), CREAM)
    cv.ring(cx, cy, S(452), S(430), ORANGE)
    cv.ring(cx, cy, S(430), S(416), INK)
    # Stitch dashes on the cream ring.
    for deg in range(0, 360, 6):
        t = math.radians(deg)
        cv.circle(S(512 + 465 * math.cos(t)), S(512 + 465 * math.sin(t)), S(5), INK)

    # --- Lettering: big, simple, correctly spelled. ---
    draw_text(cv, "NIGHT SHIFT", 512, 186, S(8), CREAM, tracking=5)
    draw_text(cv, "OPERATOR", 512, 820, S(8), AMBER, tracking=6)
    cv.star4(S(272), S(848), S(18), ORANGE)
    cv.star4(S(752), S(848), S(18), ORANGE)
    return cv


def downsample(cv):
    """Box-downsample the supersampled canvas to W x H RGB rows."""
    rows = []
    px, sw = cv.px, cv.w
    for y in range(H):
        row = bytearray()
        base0 = (2 * y) * sw * 3
        base1 = (2 * y + 1) * sw * 3
        for x in range(W):
            i0 = base0 + 6 * x
            i1 = base1 + 6 * x
            for c in range(3):
                row.append((px[i0 + c] + px[i0 + 3 + c] +
                            px[i1 + c] + px[i1 + 3 + c]) // 4)
        rows.append(bytes(row))
    return rows


def write_png(path, rows):
    def chunk(tag, data):
        body = tag + data
        return (struct.pack(">I", len(data)) + body +
                struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

    raw = b"".join(b"\x00" + row for row in rows)
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


def main():
    rows = downsample(draw_scene())
    out = "/output/entry.png"
    try:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        size = write_png(out, rows)
    except OSError:
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "entry.png")
        size = write_png(out, rows)
    print("wrote %s (%dx%d, %d bytes)" % (out, W, H, size))


if __name__ == "__main__":
    main()
