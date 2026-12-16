#!/usr/bin/env python3
"""Snowman on His First Beach Job: The Melting Ice Cream Seller.

Pure-stdlib procedural illustration. Draws an original 1024x1024 PNG of a
snowman bravely selling ice cream on a blazing beach while quietly melting.
Rendered on a 2x supersampled raster canvas, box-downsampled, and encoded
as PNG with zlib + struct only (no PIL, no dependencies).
"""

import math
import os
import struct
import zlib

OUT_SIZE = 1024
SS = 2                      # supersample factor
W = OUT_SIZE * SS
H = OUT_SIZE * SS


def C(hexstr, a=255):
    h = hexstr.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


# ---------------------------------------------------------------- canvas
class Canvas:
    """RGBA raster canvas; all drawing coords are in 1024-space."""

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.buf = bytearray(w * h * 4)

    # -- low level ------------------------------------------------------
    def _span(self, y, x0, x1, col):
        """Fill horizontal span [x0, x1) on row y (device pixels)."""
        if y < 0 or y >= self.h:
            return
        x0 = max(0, x0)
        x1 = min(self.w, x1)
        if x1 <= x0:
            return
        r, g, b, a = col
        base = (y * self.w + x0) * 4
        n = x1 - x0
        if a >= 255:
            self.buf[base:base + n * 4] = bytes((r, g, b, 255)) * n
        elif a > 0:
            ia = 255 - a
            buf = self.buf
            for i in range(base, base + n * 4, 4):
                buf[i] = (r * a + buf[i] * ia) // 255
                buf[i + 1] = (g * a + buf[i + 1] * ia) // 255
                buf[i + 2] = (b * a + buf[i + 2] * ia) // 255
                buf[i + 3] = 255

    def _blend_px(self, x, y, col):
        if 0 <= x < self.w and 0 <= y < self.h:
            r, g, b, a = col
            i = (y * self.w + x) * 4
            if a >= 255:
                self.buf[i:i + 4] = bytes((r, g, b, 255))
            elif a > 0:
                ia = 255 - a
                buf = self.buf
                buf[i] = (r * a + buf[i] * ia) // 255
                buf[i + 1] = (g * a + buf[i + 1] * ia) // 255
                buf[i + 2] = (b * a + buf[i + 2] * ia) // 255
                buf[i + 3] = 255

    # -- shapes (1024-space coords) -------------------------------------
    def rect(self, x, y, w, h, col):
        x0, y0 = int(x * SS), int(y * SS)
        x1, y1 = int((x + w) * SS), int((y + h) * SS)
        for yy in range(y0, y1):
            self._span(yy, x0, x1, col)

    def vgrad(self, x, y, w, h, top, bottom):
        steps = int(h * SS)
        for i in range(steps):
            t = i / max(1, steps - 1)
            col = tuple(int(top[k] + (bottom[k] - top[k]) * t)
                        for k in range(3)) + (255,)
            yy = int(y * SS) + i
            self._span(yy, int(x * SS), int((x + w) * SS), col)

    def ellipse(self, cx, cy, rx, ry, col, rot=0.0):
        if rot == 0.0:
            y0 = int((cy - ry) * SS)
            y1 = int((cy + ry) * SS)
            for yy in range(y0, y1 + 1):
                dy = (yy / SS - cy) / ry
                if abs(dy) >= 1:
                    continue
                dx = rx * math.sqrt(1 - dy * dy)
                self._span(yy, int((cx - dx) * SS), int((cx + dx) * SS), col)
        else:
            cr, sr = math.cos(rot), math.sin(rot)
            ext = math.hypot(rx, ry)
            x0, x1 = int((cx - ext) * SS), int((cx + ext) * SS)
            y0, y1 = int((cy - ext) * SS), int((cy + ext) * SS)
            for yy in range(y0, y1 + 1):
                py = yy / SS - cy
                for xx in range(x0, x1 + 1):
                    px = xx / SS - cx
                    u = (px * cr + py * sr) / rx
                    v = (-px * sr + py * cr) / ry
                    if u * u + v * v <= 1:
                        self._blend_px(xx, yy, col)

    def circle(self, cx, cy, r, col):
        self.ellipse(cx, cy, r, r, col)

    def polygon(self, pts, col):
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys) * SS), int(max(ys) * SS)
        n = len(pts)
        for yy in range(y0, y1 + 1):
            py = yy / SS
            xs = []
            for i in range(n):
                x1, yy1 = pts[i]
                x2, yy2 = pts[(i + 1) % n]
                if (yy1 <= py < yy2) or (yy2 <= py < yy1):
                    xs.append(x1 + (py - yy1) * (x2 - x1) / (yy2 - yy1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._span(yy, int(xs[i] * SS), int(xs[i + 1] * SS), col)

    def capsule(self, x1, y1, x2, y2, width, col):
        """Thick line segment with round caps."""
        r = width / 2.0
        minx = int((min(x1, x2) - r) * SS)
        maxx = int((max(x1, x2) + r) * SS)
        miny = int((min(y1, y2) - r) * SS)
        maxy = int((max(y1, y2) + r) * SS)
        dx, dy = x2 - x1, y2 - y1
        length2 = dx * dx + dy * dy or 1.0
        for yy in range(miny, maxy + 1):
            py = yy / SS
            # scan x-extent of capsule on this row via sampling-free spans:
            # fall back to per-pixel test but only inside tight bbox rows
            for xx in range(minx, maxx + 1):
                px = xx / SS
                t = ((px - x1) * dx + (py - y1) * dy) / length2
                t = max(0.0, min(1.0, t))
                ex = x1 + t * dx - px
                ey = y1 + t * dy - py
                if ex * ex + ey * ey <= r * r:
                    self._blend_px(xx, yy, col)

    def polyline(self, pts, width, col):
        for i in range(len(pts) - 1):
            self.capsule(pts[i][0], pts[i][1], pts[i + 1][0],
                         pts[i + 1][1], width, col)

    def arc(self, cx, cy, rx, ry, a0, a1, width, col, steps=48):
        pts = []
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
        self.polyline(pts, width, col)

    def ring(self, cx, cy, rx, ry, width, col):
        self.arc(cx, cy, rx, ry, 0, math.tau, width, col, steps=72)


# ---------------------------------------------------------------- helpers
def droplet(cv, cx, cy, r, col, tilt=0.0):
    """Teardrop: circle + tapered tip above."""
    cv.circle(cx, cy, r, col)
    tipx = cx + math.sin(tilt) * r * 2.1
    tipy = cy - math.cos(tilt) * r * 2.1
    cv.polygon([(cx - r * 0.82, cy - r * 0.25),
                (cx + r * 0.82, cy - r * 0.25),
                (tipx, tipy)], col)


def cone_icecream(cv, cx, cy, scale, scoop_col, drip=True):
    """Ice-cream cone; (cx, cy) = centre of the scoop."""
    s = scale
    # waffle cone
    cv.polygon([(cx - 34 * s, cy + 18 * s), (cx + 34 * s, cy + 18 * s),
                (cx, cy + 118 * s)], C("#e0a458"))
    cv.polygon([(cx - 34 * s, cy + 18 * s), (cx + 6 * s, cy + 18 * s),
                (cx, cy + 118 * s)], C("#c98a3e"))
    for i in range(-2, 3):                      # waffle cross-hatch
        cv.capsule(cx + i * 13 * s - 16 * s, cy + 26 * s,
                   cx + i * 13 * s + 8 * s, cy + 78 * s, 3.2 * s,
                   C("#b97a33", 170))
        cv.capsule(cx + i * 13 * s + 16 * s, cy + 26 * s,
                   cx + i * 13 * s - 8 * s, cy + 78 * s, 3.2 * s,
                   C("#b97a33", 170))
    # scoop with melty skirt
    cv.circle(cx, cy, 40 * s, scoop_col)
    for dx, rr, ln in ((-30, 13, 30), (-10, 15, 44), (12, 14, 34),
                       (30, 12, 24)):
        cv.ellipse(cx + dx * s, cy + (24 + ln / 2) * s, rr * s,
                   (ln / 2 + 8) * s, scoop_col)
    cv.ellipse(cx - 14 * s, cy - 16 * s, 15 * s, 10 * s,
               C("#ffffff", 110), rot=-0.5)
    if drip:
        droplet(cv, cx + 44 * s, cy + 78 * s, 7 * s, scoop_col, tilt=0.25)
        droplet(cv, cx - 40 * s, cy + 58 * s, 5.5 * s, scoop_col, tilt=-0.3)


def cloud(cv, cx, cy, s):
    col = C("#ffffff", 235)
    cv.ellipse(cx, cy, 78 * s, 30 * s, col)
    cv.circle(cx - 44 * s, cy - 8 * s, 32 * s, col)
    cv.circle(cx + 6 * s, cy - 22 * s, 42 * s, col)
    cv.circle(cx + 52 * s, cy - 6 * s, 30 * s, col)
    cv.ellipse(cx, cy + 16 * s, 70 * s, 16 * s, C("#dcefff", 200))


def gull(cv, cx, cy, s, flip=1):
    col = C("#ffffff")
    ink = C("#33526b")
    cv.ellipse(cx, cy, 30 * s, 15 * s, col, rot=0.12 * flip)
    cv.circle(cx + 28 * s * flip, cy - 10 * s, 12 * s, col)
    cv.polygon([(cx + 38 * s * flip, cy - 13 * s),
                (cx + 56 * s * flip, cy - 8 * s),
                (cx + 38 * s * flip, cy - 5 * s)], C("#ff9f2e"))
    cv.circle(cx + 31 * s * flip, cy - 12 * s, 2.6 * s, ink)
    # raised wing
    cv.polygon([(cx - 6 * s, cy - 6 * s), (cx - 44 * s * flip, cy - 40 * s),
                (cx - 20 * s * flip, cy + 2 * s)], C("#e8f3fb"))
    cv.polygon([(cx - 44 * s * flip, cy - 40 * s),
                (cx - 34 * s * flip, cy - 22 * s),
                (cx - 20 * s * flip, cy + 2 * s)], C("#c9dfee"))
    # tail
    cv.polygon([(cx - 28 * s * flip, cy - 2 * s),
                (cx - 48 * s * flip, cy - 10 * s),
                (cx - 46 * s * flip, cy + 6 * s)], col)


# ---------------------------------------------------------------- scene
def draw(cv):
    # ---- sky -----------------------------------------------------------
    cv.vgrad(0, 0, 1024, 560, C("#25a9f2"), C("#c9f1ff"))

    # ---- sun (top-left, smug, wearing shades) --------------------------
    sx, sy = 148, 148
    for i in range(12):
        a = i * math.tau / 12 + 0.18
        long = 168 if i % 2 == 0 else 138
        cv.capsule(sx + math.cos(a) * 96, sy + math.sin(a) * 96,
                   sx + math.cos(a) * long, sy + math.sin(a) * long,
                   17, C("#ffb52e"))
    cv.circle(sx, sy, 104, C("#ffd23e"))
    cv.circle(sx, sy, 92, C("#ffe066"))
    cv.ellipse(sx - 34, sy - 40, 34, 20, C("#fff3b0", 160), rot=-0.6)
    # sunglasses
    cv.capsule(sx - 78, sy - 22, sx + 78, sy - 26, 9, C("#263238"))
    cv.ellipse(sx - 40, sy - 8, 34, 27, C("#263238"))
    cv.ellipse(sx + 42, sy - 10, 34, 27, C("#263238"))
    cv.capsule(sx - 58, sy - 24, sx - 34, sy + 2, 7, C("#ffffff", 150))
    cv.capsule(sx + 24, sy - 26, sx + 48, sy, 7, C("#ffffff", 150))
    # smug grin + cheeks
    cv.arc(sx + 6, sy + 26, 34, 24, 0.25, math.pi - 0.7, 8, C("#b96a00"))
    cv.ellipse(sx - 62, sy + 30, 15, 9, C("#ff9e57", 170))
    cv.ellipse(sx + 70, sy + 28, 15, 9, C("#ff9e57", 170))

    cloud(cv, 470, 96, 0.85)
    cloud(cv, 836, 150, 1.05)
    cloud(cv, 660, 66, 0.6)

    gull(cv, 560, 196, 0.8, flip=1)
    gull(cv, 545, 312, 0.55, flip=1)
    gull(cv, 262, 200, 0.5, flip=1)

    # ---- sea -----------------------------------------------------------
    cv.vgrad(0, 496, 1024, 196, C("#12b5c9"), C("#5fe0d8"))
    cv.rect(0, 496, 1024, 5, C("#e8fbff", 200))
    # sparkle dashes
    for (x, y, ln) in [(60, 540, 46), (180, 585, 60), (90, 632, 40),
                       (700, 545, 54), (860, 600, 66), (640, 632, 42),
                       (300, 530, 38), (940, 540, 40), (480, 560, 44)]:
        cv.capsule(x, y, x + ln, y, 6, C("#ffffff", 150))
    # little sailboat
    bx, by = 104, 478
    cv.polygon([(bx, by - 74), (bx, by - 6), (bx + 44, by - 6)],
               C("#ffffff"))
    cv.polygon([(bx - 5, by - 58), (bx - 5, by - 6), (bx - 34, by - 6)],
               C("#ffd9e8"))
    cv.polygon([(bx - 40, by), (bx + 52, by), (bx + 38, by + 18),
                (bx - 26, by + 18)], C("#e4572e"))
    cv.capsule(bx, by - 78, bx, by + 2, 5, C("#7a4a21"))

    # ---- sand ----------------------------------------------------------
    cv.polygon([(0, 664), (1024, 640), (1024, 1024), (0, 1024)],
               C("#ffe3a3"))
    cv.ellipse(180, 760, 340, 90, C("#ffedb8"))
    cv.ellipse(880, 900, 360, 130, C("#ffedb8"))
    # foamy shoreline scallops
    for i in range(9):
        cx = 40 + i * 122
        cy = 662 - i * 2.6
        cv.ellipse(cx, cy, 74, 12, C("#ffffff", 165))
    for i in range(8):
        cx = 100 + i * 122
        cy = 690 - i * 2.6
        cv.ellipse(cx, cy, 58, 12, C("#ffffff", 130))
    # sand speckles
    speck = [(70, 820), (150, 940), (260, 880), (620, 960), (720, 900),
             (940, 820), (80, 720), (980, 960), (540, 860), (330, 980),
             (660, 790), (200, 790)]
    for (x, y) in speck:
        cv.ellipse(x, y, 9, 4, C("#f2c979"))

    # starfish + shells (foreground left)
    def starfish(cx, cy, s, col):
        pts = []
        for i in range(10):
            a = -math.pi / 2 + i * math.pi / 5
            r = (34 if i % 2 == 0 else 15) * s
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        cv.polygon(pts, col)
        cv.circle(cx, cy, 6 * s, C("#ffffff", 140))
    starfish(96, 946, 1.0, C("#ff8c42"))
    starfish(962, 724, 0.7, C("#ff6b9d"))
    cv.ellipse(196, 986, 26, 16, C("#ffc7dd"))
    cv.arc(196, 990, 18, 11, math.pi, math.tau, 4, C("#f28bb4"))
    cv.ellipse(596, 990, 22, 13, C("#cdb4f6"))

    # ---- shadows -------------------------------------------------------
    cv.ellipse(408, 928, 240, 40, C("#e8b96a", 160))
    cv.ellipse(806, 912, 190, 32, C("#e8b96a", 160))

    # ---- ice-cream cart (right) ---------------------------------------
    # umbrella pole behind cart
    cv.capsule(800, 300, 800, 700, 10, C("#8a5a2b"))
    # cart body
    cv.rect(668, 640, 292, 196, C("#fff6ec"))
    for i in range(6):                      # pink stripes on body
        if i % 2 == 0:
            cv.rect(668 + i * 49, 640, 49, 196, C("#ffb3c9"))
    cv.rect(668, 640, 292, 196, C("#000000", 0))
    cv.rect(668, 824, 292, 12, C("#e4572e"))
    # counter top
    cv.rect(652, 618, 324, 28, C("#8a5a2b"))
    cv.rect(652, 618, 324, 9, C("#a9743f"))
    # glass case with tubs
    cv.rect(684, 516, 196, 104, C("#dff6ff", 150))
    tub_cols = ["#ff6b9d", "#7fe0a8", "#ffe066", "#8ecbff"]
    for i, tc in enumerate(tub_cols):
        tx = 700 + i * 46
        cv.rect(tx, 566, 40, 48, C("#f4f4f4"))
        cv.ellipse(tx + 20, 566, 20, 9, C(tc))
        cv.circle(tx + 20, 552, 15, C(tc))
    cv.rect(684, 516, 196, 8, C("#ffffff", 200))
    cv.capsule(700, 612, 770, 528, 10, C("#ffffff", 110))
    cv.rect(680, 512, 204, 8, C("#e4572e"))
    # cone stand with three cones
    cv.rect(892, 596, 76, 22, C("#8a5a2b"))
    cone_icecream(cv, 906, 540, 0.52, C("#ff6b9d"), drip=False)
    cone_icecream(cv, 940, 532, 0.52, C("#7fe0a8"), drip=False)
    # big cone emblem on cart front (no text, just the picture)
    cone_icecream(cv, 814, 688, 0.9, C("#ff8fab"), drip=False)
    # wheels + handle
    for wx in (716, 912):
        cv.circle(wx, 862, 34, C("#5b3a1a"))
        cv.circle(wx, 862, 24, C("#8a5a2b"))
        cv.circle(wx, 862, 9, C("#ffd23e"))
        for k in range(4):
            a = k * math.pi / 4
            cv.capsule(wx - math.cos(a) * 22, 862 - math.sin(a) * 22,
                       wx + math.cos(a) * 22, 862 + math.sin(a) * 22,
                       5, C("#5b3a1a"))

    # umbrella canopy (striped wedges) over the cart
    ux, uy = 800, 322
    wedge_cols = ["#ff5d73", "#fff6ec"]
    for i in range(8):
        a0 = math.pi + i * math.pi / 8
        a1 = math.pi + (i + 1) * math.pi / 8
        pts = [(ux, uy)]
        for j in range(9):
            a = a0 + (a1 - a0) * j / 8
            pts.append((ux + 218 * math.cos(a), uy + 150 * math.sin(a)))
        cv.polygon(pts, C(wedge_cols[i % 2]))
    for i in range(9):                      # scalloped rim
        a = math.pi + i * math.pi / 8
        cv.circle(ux + 218 * math.cos(a), uy + 150 * math.sin(a), 17,
                  C(wedge_cols[i % 2]))
    for i in range(8):                      # scalloped skirt
        cv.circle(ux - 191 + i * 54.5, uy + 4, 29, C(wedge_cols[i % 2]))
    cv.capsule(ux, uy - 6, ux, uy - 44, 8, C("#8a5a2b"))
    cv.circle(ux, uy - 50, 11, C("#ffd23e"))

    # ---- snowman -------------------------------------------------------
    mx = 398                                # snowman centre x
    # melt puddle first (under body)
    cv.ellipse(mx + 6, 922, 238, 44, C("#a8e2ff"))
    cv.ellipse(mx - 130, 938, 90, 24, C("#a8e2ff"))
    cv.ellipse(mx + 168, 934, 96, 26, C("#a8e2ff"))
    cv.ellipse(mx - 40, 916, 150, 26, C("#d6f2ff"))
    cv.ellipse(mx + 90, 940, 60, 12, C("#d6f2ff"))
    droplet(cv, mx - 228, 902, 11, C("#a8e2ff"), tilt=-0.4)
    droplet(cv, mx + 244, 896, 10, C("#a8e2ff"), tilt=0.4)

    snow = C("#ffffff")
    snow_sh = C("#bfe3fa", 75)
    snow_line = C("#b7dcf5")

    # bottom ball: wide, squashed, drooping skirt of melt
    cv.ellipse(mx, 796, 201, 144, snow_line)
    cv.ellipse(mx, 792, 196, 140, snow)
    cv.ellipse(mx - 150, 862, 74, 52, snow)
    cv.ellipse(mx + 152, 858, 78, 56, snow)
    cv.ellipse(mx, 884, 170, 52, snow)
    cv.ellipse(mx + 108, 830, 96, 84, snow_sh)          # shade right
    cv.ellipse(mx, 792, 196, 140, C("#000000", 0))
    cv.ellipse(mx - 70, 716, 88, 44, C("#ffffff"))      # relight top-left
    # melt drips running down the bottom ball
    for (dx, ln) in [(-168, 66), (-96, 92), (40, 78), (150, 60)]:
        cv.ellipse(mx + dx, 806 + ln / 2, 13, ln / 2, C("#eaf7ff"))
        cv.circle(mx + dx, 812 + ln, 14, C("#eaf7ff"))

    # middle ball (leaning slightly, sagging)
    cv.ellipse(mx - 6, 596, 153, 132, snow_line)
    cv.ellipse(mx - 6, 592, 148, 128, snow)
    cv.ellipse(mx + 84, 626, 80, 78, snow_sh)
    cv.ellipse(mx - 58, 522, 74, 40, C("#ffffff"))
    cv.ellipse(mx - 128, 650, 44, 58, snow)             # droop left
    cv.ellipse(mx + 122, 644, 42, 62, snow)             # droop right

    # coal buttons (one sliding off!)
    cv.circle(mx - 8, 548, 11, C("#263238"))
    cv.circle(mx - 2, 596, 11, C("#263238"))
    cv.circle(mx + 108, 656, 11, C("#263238"))          # slipped sideways
    cv.capsule(mx + 30, 622, mx + 100, 648, 5, C("#cfeafb"))

    # apron from the waist down: striped vendor apron
    apron = [(mx - 84, 622), (mx + 80, 622), (mx + 114, 792),
             (mx + 54, 826), (mx - 60, 826), (mx - 116, 792)]
    cv.polygon(apron, C("#fff6ec"))
    for i in range(-3, 4):
        if i % 2 == 0:
            top_x = mx + i * 24
            bot_x = mx + i * 31
            cv.polygon([(top_x - 12, 622), (top_x + 12, 622),
                        (bot_x + 15, 820), (bot_x - 15, 820)],
                       C("#ffb3c9", 200))
    cv.polygon([(mx - 84, 622), (mx + 80, 622), (mx + 86, 650),
                (mx - 90, 650)], C("#ff5d73"))         # waistband
    # pocket with a spare cone peeking out
    cone_icecream(cv, mx - 2, 670, 0.55, C("#8ecbff"), drip=False)
    cv.polygon([(mx - 54, 714), (mx + 50, 714), (mx + 40, 792),
                (mx - 44, 792)], C("#ffe3ec"))
    cv.polygon([(mx - 54, 714), (mx + 50, 714), (mx + 46, 742),
                (mx - 50, 742)], C("#ff8fab"))
    # apron neck straps
    cv.capsule(mx - 78, 628, mx - 50, 512, 11, C("#ff5d73"))
    cv.capsule(mx + 74, 628, mx + 46, 512, 11, C("#ff5d73"))

    # stick arms: left waving bravely, right offering a cone
    bark = C("#7a4a21")
    # left arm up (cheerful wave, fingers drooping)
    cv.capsule(mx - 128, 576, mx - 232, 470, 15, bark)
    cv.capsule(mx - 232, 470, mx - 272, 404, 11, bark)
    cv.capsule(mx - 272, 404, mx - 306, 372, 8, bark)
    cv.capsule(mx - 272, 404, mx - 262, 356, 8, bark)
    cv.capsule(mx - 272, 404, mx - 228, 374, 8, bark)
    # right arm out toward the cart, holding the hero cone
    cv.capsule(mx + 126, 584, mx + 216, 520, 15, bark)
    cv.capsule(mx + 216, 520, mx + 238, 486, 11, bark)
    cv.capsule(mx + 238, 486, mx + 272, 470, 8, bark)
    cv.capsule(mx + 238, 486, mx + 246, 448, 8, bark)
    # hero melting cone in right hand
    cone_icecream(cv, mx + 252, 420, 0.92, C("#ff6b9d"), drip=True)
    # ice-cream scoop raised in the left hand, ready for business
    cv.capsule(mx - 272, 404, mx - 312, 352, 10, C("#9aa7b1"))
    cv.ellipse(mx - 322, 340, 27, 21, C("#c3ced6"), rot=0.7)
    cv.ellipse(mx - 328, 334, 16, 11, C("#eef4f8"), rot=0.7)
    cv.circle(mx - 330, 326, 13, C("#ff8fab"))          # scoop of pink
    droplet(cv, mx - 344, 352, 6, C("#ff8fab"), tilt=-0.4)

    # head: tilted, one cheek sagging
    hx, hy = mx - 4, 392
    cv.ellipse(hx, hy + 4, 123, 112, snow_line)
    cv.ellipse(hx, hy, 118, 108, snow)
    cv.ellipse(hx + 66, hy + 40, 62, 62, snow_sh)
    cv.ellipse(hx - 44, hy - 56, 58, 34, C("#ffffff"))
    cv.ellipse(hx - 92, hy + 62, 42, 52, snow)          # sagging cheek
    cv.ellipse(hx + 34, hy + 96, 52, 30, snow)          # chin drip mass
    droplet(cv, hx + 58, hy + 138, 10, C("#eaf7ff"))
    droplet(cv, hx - 108, hy + 122, 8, C("#eaf7ff"), tilt=-0.3)

    # bow tie at the neck (over the chin drip)
    cv.polygon([(mx - 4, 514), (mx - 54, 490), (mx - 54, 540)],
               C("#ff5d73"))
    cv.polygon([(mx + 4, 514), (mx + 54, 490), (mx + 54, 540)],
               C("#ff5d73"))
    cv.circle(mx, 515, 13, C("#d63a52"))

    # tall paper vendor hat, tilted and sliding off
    hat = [(hx - 64, hy - 150), (hx + 54, hy - 164), (hx + 70, hy - 72),
           (hx - 54, hy - 60)]
    cv.polygon(hat, C("#fff6ec"))
    for i in range(5):
        t0, t1 = i / 5, (i + 0.5) / 5
        if i % 2 == 0:
            cv.polygon([
                (hx - 64 + 118 * t0, hy - 150 - 14 * t0),
                (hx - 64 + 118 * t1, hy - 150 - 14 * t1),
                (hx - 54 + 124 * t1, hy - 60 - 12 * t1),
                (hx - 54 + 124 * t0, hy - 60 - 12 * t0)],
                C("#ff5d73"))
    cv.polygon([(hx - 60, hy - 84), (hx + 74, hy - 96), (hx + 78, hy - 68),
                (hx - 56, hy - 56)], C("#d63a52"))      # hat band
    droplet(cv, hx + 88, hy - 52, 8, C("#bfe9ff"), tilt=0.5)

    # face: brave grin, panicked side-eye toward the sun
    ink = C("#263238")
    # eyes (white + pupils darting up-left at the sun)
    for ex in (hx - 46, hx + 34):
        cv.ellipse(ex, hy - 18, 21, 25, C("#ffffff"))
        cv.ring(ex, hy - 18, 21, 25, 3.5, C("#263238", 170))
        cv.circle(ex - 11, hy - 29, 9, ink)
        cv.circle(ex - 14, hy - 33, 3.2, C("#ffffff"))
    # worried brows, inner ends raised
    cv.polyline([(hx - 70, hy - 48), (hx - 46, hy - 60), (hx - 22, hy - 62)],
                8, ink)
    cv.polyline([(hx + 12, hy - 62), (hx + 36, hy - 60), (hx + 58, hy - 48)],
                8, ink)
    # carrot nose drooping down-right
    cv.polygon([(hx - 6, hy + 2), (hx + 8, hy + 26), (hx + 108, hy + 52)],
               C("#ff7b1c"))
    cv.polygon([(hx - 6, hy + 2), (hx + 108, hy + 52), (hx + 30, hy + 12)],
               C("#ffa04d"))
    cv.capsule(hx + 34, hy + 20, hx + 40, hy + 34, 5, C("#d95f06"))
    cv.capsule(hx + 62, hy + 32, hx + 66, hy + 43, 5, C("#d95f06"))
    droplet(cv, hx + 112, hy + 74, 7, C("#bfe9ff"))
    # brave open grin: round mouth, teeth up top, tongue below
    mouth = [(hx - 58, hy + 50), (hx + 40, hy + 44)]
    for i in range(1, 16):
        a = i * math.pi / 16
        mouth.append((hx - 9 + 49 * math.cos(a), hy + 47 + 46 * math.sin(a)))
    cv.polygon(mouth, C("#7a2e2e"))
    cv.ellipse(hx - 10, hy + 84, 27, 12, C("#ff8fab"))  # tongue
    cv.polygon([(hx - 58, hy + 50), (hx + 40, hy + 44), (hx + 34, hy + 60),
                (hx - 50, hy + 64)], C("#ffffff"))      # teeth band
    for tx in (hx - 34, hx - 9, hx + 16):
        cv.capsule(tx, hy + 48, tx - 2, hy + 61, 3.5, C("#d8dee3"))
    cv.arc(hx - 9, hy + 47, 49, 46, 0.05, math.pi - 0.05, 5, ink)
    # blush + sweat
    cv.ellipse(hx - 84, hy + 38, 19, 12, C("#ffb3c9", 200))
    cv.ellipse(hx + 78, hy + 30, 17, 11, C("#ffb3c9", 200))
    for (dx, dy, r, tilt) in [(-138, -34, 12, -0.7), (-122, 34, 10, -0.9),
                              (132, -52, 12, 0.7), (142, 18, 10, 0.9),
                              (-96, -96, 9, -0.5), (104, -104, 9, 0.5)]:
        droplet(cv, hx + dx, hy + dy, r, C("#4fc3ff"), tilt=tilt)
        cv.circle(hx + dx - r * 0.3, hy + dy - r * 0.3, r * 0.32,
                  C("#ffffff", 200))

    # heat waves curling off the snowman
    for (x0, y0) in [(mx + 196, 716), (mx - 206, 560)]:
        pts = [(x0 + 13 * math.sin(t * 2.4), y0 - t * 24)
               for t in [i * 0.55 for i in range(7)]]
        cv.polyline(pts, 6, C("#ff9f2e", 130))

    # ---- foreground props ---------------------------------------------
    # bucket & spade (left)
    cv.polygon([(120, 826), (216, 826), (202, 922), (134, 922)],
               C("#ff5d73"))
    cv.polygon([(120, 826), (158, 826), (150, 922), (134, 922)],
               C("#d63a52"))
    cv.ellipse(168, 826, 48, 13, C("#ffd23e"))
    cv.ellipse(168, 820, 40, 10, C("#ffe9a8"))
    cv.arc(168, 826, 52, 44, math.pi, math.tau, 8, C("#ffd23e"))
    cv.capsule(238, 900, 286, 838, 11, C("#12b5c9"))
    cv.ellipse(296, 824, 20, 30, C("#12b5c9"), rot=0.6)
    cv.ring(232, 908, 13, 13, 8, C("#0e93a5"))

    # little crab, also sweating, eyeing the puddle
    cxr, cyr = 664, 946
    cv.ellipse(cxr, cyr, 42, 28, C("#ff6b4a"))
    cv.ellipse(cxr, cyr - 8, 30, 16, C("#ff8c66"))
    for sgn in (-1, 1):
        cv.capsule(cxr + sgn * 34, cyr + 12, cxr + sgn * 58, cyr + 26,
                   9, C("#e4572e"))
        cv.capsule(cxr + sgn * 36, cyr + 20, cxr + sgn * 62, cyr + 38,
                   9, C("#e4572e"))
        cv.circle(cxr + sgn * 56, cyr - 22, 17, C("#ff6b4a"))   # claw
        cv.polygon([(cxr + sgn * 56, cyr - 38), (cxr + sgn * 78, cyr - 48),
                    (cxr + sgn * 70, cyr - 24)], C("#ff6b4a"))
        cv.capsule(cxr + sgn * 14, cyr - 22, cxr + sgn * 16, cyr - 44,
                   6, C("#e4572e"))
        cv.circle(cxr + sgn * 16, cyr - 48, 9, C("#ffffff"))
        cv.circle(cxr + sgn * 13, cyr - 50, 4.2, ink)
    cv.arc(cxr, cyr + 2, 14, 9, 0.3, math.pi - 0.3, 5, C("#7a2e1a"))
    droplet(cv, cxr + 52, cyr - 62, 7, C("#7fd4ff"), tilt=0.6)


# ---------------------------------------------------------------- output
def downsample(cv):
    """Box-downsample SSxSS -> OUT_SIZE, return raw RGB rows."""
    rows = []
    buf, w = cv.buf, cv.w
    for oy in range(OUT_SIZE):
        row = bytearray(OUT_SIZE * 3)
        for ox in range(OUT_SIZE):
            r = g = b = 0
            for dy in range(SS):
                base = ((oy * SS + dy) * w + ox * SS) * 4
                for dx in range(SS):
                    i = base + dx * 4
                    r += buf[i]
                    g += buf[i + 1]
                    b += buf[i + 2]
            n = SS * SS
            j = ox * 3
            row[j] = r // n
            row[j + 1] = g // n
            row[j + 2] = b // n
        rows.append(bytes(row))
    return rows


def write_png(path, rows):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + row for row in rows)
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", OUT_SIZE, OUT_SIZE,
                                        8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    cv = Canvas(W, H)
    draw(cv)
    size = write_png(os.path.join(out_dir, "entry.png"), downsample(cv))
    print(f"wrote {os.path.join(out_dir, 'entry.png')} "
          f"({OUT_SIZE}x{OUT_SIZE}, {size} bytes)")


if __name__ == "__main__":
    main()
