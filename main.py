#!/usr/bin/env python3
"""Snowman on His First Beach Job: The Melting Ice Cream Seller.

A pure-standard-library raster renderer.  The scene is drawn on a
2048x2048 supersampled framebuffer (2x), box-downsampled to 1024x1024,
and written as a PNG with a hand-written encoder.  No third-party
libraries, no network, deterministic output.
"""

import math
import os
import random
import struct
import zlib

SIZE = 1024          # final image edge, in pixels
SS = 2               # supersampling factor
W = SIZE * SS        # framebuffer edge

# Palette (rich, saturated, children's-book colours)
BROWN = (62, 48, 40)          # warm dark-brown outline
WHITE = (252, 254, 255)
SNOW_SHADE = (203, 233, 250)
PALE_BLUE = (165, 220, 245)
MELT_BLUE = (140, 205, 240)
RED = (228, 52, 52)
DARK_RED = (190, 38, 44)
PINK = (255, 140, 180)
LIGHT_PINK = (255, 190, 215)
CREAM = (255, 248, 225)
TEAL = (24, 150, 190)
DARK_TEAL = (16, 120, 160)
ORANGE = (245, 130, 32)
GOLD = (255, 205, 60)
TAN = (222, 170, 105)
DARK_TAN = (190, 135, 72)
MINT = (140, 230, 190)
YELLOW = (255, 225, 110)
PURPLE = (185, 150, 235)
BLACK = (35, 32, 38)


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


class Canvas:
    """RGB framebuffer with scanline-span filled primitives.

    All public coordinates are in final-image (1024) space; they are
    scaled by SS internally.
    """

    def __init__(self):
        self.buf = bytearray(W * W * 3)

    # -- low level -----------------------------------------------------
    def span(self, y, x0, x1, colour):
        """Fill one framebuffer row segment [x0, x1] inclusive."""
        if y < 0 or y >= W:
            return
        if x0 < 0:
            x0 = 0
        if x1 >= W:
            x1 = W - 1
        if x1 < x0:
            return
        start = (y * W + x0) * 3
        self.buf[start:start + (x1 - x0 + 1) * 3] = bytes(colour) * (x1 - x0 + 1)

    # -- filled shapes -------------------------------------------------
    def rect(self, x0, y0, x1, y1, colour):
        ya, yb = int(round(y0 * SS)), int(round(y1 * SS))
        xa, xb = int(round(x0 * SS)), int(round(x1 * SS))
        for y in range(ya, yb + 1):
            self.span(y, xa, xb, colour)

    def ellipse(self, cx, cy, rx, ry, colour):
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        ya, yb = int(math.floor(cy - ry)), int(math.ceil(cy + ry))
        for y in range(ya, yb + 1):
            t = (y - cy) / ry
            if -1.0 <= t <= 1.0:
                dx = rx * math.sqrt(1.0 - t * t)
                self.span(y, int(math.floor(cx - dx)), int(math.ceil(cx + dx)), colour)

    def ellipse_box(self, x0, y0, x1, y1, colour):
        self.ellipse((x0 + x1) / 2.0, (y0 + y1) / 2.0,
                     (x1 - x0) / 2.0, (y1 - y0) / 2.0, colour)

    def outlined_ellipse(self, cx, cy, rx, ry, fill, outline=BROWN, width=6):
        self.ellipse(cx, cy, rx, ry, outline)
        self.ellipse(cx, cy, rx - width, ry - width, fill)

    def polygon(self, points, colour):
        pts = [(x * SS, y * SS) for x, y in points]
        ys = [p[1] for p in pts]
        ya, yb = int(math.floor(min(ys))), int(math.ceil(max(ys)))
        n = len(pts)
        for y in range(ya, yb + 1):
            yc = y + 0.5
            nodes = []
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                if (y0 <= yc < y1) or (y1 <= yc < y0):
                    nodes.append(x0 + (yc - y0) * (x1 - x0) / (y1 - y0))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.span(y, int(math.floor(nodes[i])),
                          int(math.ceil(nodes[i + 1])), colour)

    def rounded_rect(self, x0, y0, x1, y1, radius, colour):
        ya, yb = int(round(y0 * SS)), int(round(y1 * SS))
        for y in range(ya, yb + 1):
            yy = y / SS
            inset = 0.0
            if yy < y0 + radius:
                d = (y0 + radius) - yy
                inset = radius - math.sqrt(max(0.0, radius * radius - d * d))
            elif yy > y1 - radius:
                d = yy - (y1 - radius)
                inset = radius - math.sqrt(max(0.0, radius * radius - d * d))
            self.span(y, int(round((x0 + inset) * SS)),
                      int(round((x1 - inset) * SS)), colour)

    def outlined_rounded_rect(self, x0, y0, x1, y1, radius, fill,
                              outline=BROWN, width=6):
        self.rounded_rect(x0, y0, x1, y1, radius, outline)
        self.rounded_rect(x0 + width, y0 + width, x1 - width, y1 - width,
                          max(2, radius - width), fill)

    # -- strokes -------------------------------------------------------
    def disc(self, cx, cy, r, colour):
        self.ellipse(cx, cy, r, r, colour)

    def line(self, x0, y0, x1, y1, width, colour):
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(dist / max(1.0, width * 0.32)))
        for i in range(steps + 1):
            t = i / steps
            self.disc(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                      width / 2.0, colour)

    def polyline(self, points, width, colour, closed=False):
        pts = list(points) + ([points[0]] if closed else [])
        for i in range(len(pts) - 1):
            self.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1],
                      width, colour)

    def arc(self, cx, cy, rx, ry, a0, a1, width, colour):
        """Elliptical arc; angles in degrees, 0 = right, 90 = down."""
        sweep = abs(a1 - a0)
        # Step by arc length so wide, shallow arcs stay continuous.
        arc_len = math.radians(sweep) * max(rx, ry)
        steps = max(2, int(arc_len / max(1.0, width * 0.32)))
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            self.disc(cx + rx * math.cos(a), cy + ry * math.sin(a),
                      width / 2.0, colour)

    def outlined_polygon(self, points, fill, outline=BROWN, width=5):
        self.polygon(points, fill)
        self.polyline(points, width, outline, closed=True)


# ----------------------------------------------------------------------
# Scene pieces
# ----------------------------------------------------------------------

def gradient_band(cv, y0, y1, top, bottom):
    ya, yb = int(round(y0 * SS)), int(round(y1 * SS))
    for y in range(ya, yb + 1):
        t = (y - ya) / max(1, (yb - ya))
        cv.span(y, 0, W - 1, lerp(top, bottom, t))


def cloud(cv, cx, cy, scale):
    for dx, dy, rx, ry in ((0, 14, 95, 34), (-62, 4, 55, 38),
                           (58, 2, 62, 42), (-8, -22, 58, 44),
                           (38, -14, 48, 38)):
        cv.ellipse(cx + dx * scale, cy + dy * scale + 7,
                   rx * scale, ry * scale, (205, 238, 250))
    for dx, dy, rx, ry in ((0, 12, 95, 34), (-62, 2, 55, 38),
                           (58, 0, 62, 42), (-8, -24, 58, 44),
                           (38, -16, 48, 38)):
        cv.ellipse(cx + dx * scale, cy + dy * scale,
                   rx * scale, ry * scale, WHITE)


def sun(cv, cx, cy, r):
    # Triangular rays, alternating lengths.
    for i in range(12):
        a = math.radians(i * 30 + 8)
        tip_r = r + (46 if i % 2 == 0 else 32)
        half = math.radians(10)
        p1 = (cx + (r - 12) * math.cos(a - half),
              cy + (r - 12) * math.sin(a - half))
        p2 = (cx + (r - 12) * math.cos(a + half),
              cy + (r - 12) * math.sin(a + half))
        tip = (cx + tip_r * math.cos(a), cy + tip_r * math.sin(a))
        cv.outlined_polygon([p1, tip, p2], ORANGE, BROWN, 4)
    cv.outlined_ellipse(cx, cy, r, r, GOLD, BROWN, 6)
    cv.ellipse(cx - 34, cy - 38, 42, 26, (255, 226, 120))   # sheen
    # Cheerful antagonist face, glancing down-left at the snowman.
    cv.ellipse(cx - 58, cy + 26, 22, 14, (255, 165, 110))
    cv.ellipse(cx + 58, cy + 26, 22, 14, (255, 165, 110))
    cv.disc(cx - 36, cy - 14, 10, BROWN)
    cv.disc(cx + 34, cy - 14, 10, BROWN)
    cv.disc(cx - 39, cy - 18, 3.5, WHITE)
    cv.disc(cx + 31, cy - 18, 3.5, WHITE)
    cv.arc(cx - 36, cy - 34, 18, 12, 200, 335, 6, BROWN)
    cv.arc(cx + 34, cy - 34, 18, 12, 205, 340, 6, BROWN)
    cv.arc(cx, cy + 8, 42, 34, 18, 162, 8, BROWN)            # big grin
    cv.arc(cx, cy + 8, 30, 24, 30, 150, 5, (220, 120, 40))


def teardrop(cv, cx, cy, w, h, fill=MELT_BLUE, outline=(70, 150, 200)):
    """Rounded melt / sweat drop: point at the top, round belly below."""
    pts = [(cx, cy - h / 2.0),
           (cx + w * 0.30, cy - h * 0.08),
           (cx + w * 0.50, cy + h * 0.16)]
    for i in range(1, 8):
        a = math.radians(-20 + i * 28)
        pts.append((cx + (w / 2.0) * math.cos(a),
                    cy + h * 0.16 + (h * 0.34) * math.sin(a)))
    pts += [(cx - w * 0.50, cy + h * 0.16),
            (cx - w * 0.30, cy - h * 0.08)]
    cv.outlined_polygon(pts, fill, outline, 4)
    cv.ellipse(cx - w * 0.16, cy + h * 0.14, w * 0.13, h * 0.16, WHITE)


def cone(cv, cx, top_y, w, h):
    """Waffle cone: triangle with shrinking cross-hatch lines."""
    left, right, tip = (cx - w / 2.0, top_y), (cx + w / 2.0, top_y), (cx, top_y + h)
    cv.outlined_polygon([left, right, tip], TAN, BROWN, 5)
    for f in (0.22, 0.45, 0.68):
        y = top_y + h * f
        half = (w / 2.0) * (1.0 - f) - 4
        if half > 3:
            cv.line(cx - half, y, cx + half, y, 3.5, DARK_TAN)
    for s in (-1, 1):
        cv.line(cx + s * w * 0.30, top_y + 5, cx + s * w * 0.06,
                top_y + h * 0.62, 3.5, DARK_TAN)


def scoop(cv, cx, cy, r, colour):
    cv.outlined_ellipse(cx, cy, r, r * 0.94, colour, BROWN, 5)
    for dx in (-0.55, 0.0, 0.55):                            # drippy skirt
        cv.ellipse(cx + dx * r, cy + r * 0.82, r * 0.30, r * 0.34, colour)
        cv.arc(cx + dx * r, cy + r * 0.82, r * 0.30, r * 0.34,
               0, 180, 4, BROWN)
    cv.ellipse(cx - r * 0.34, cy - r * 0.36, r * 0.30, r * 0.18, WHITE)


def mini_cone(cv, cx, cy, colour):
    cone(cv, cx, cy + 16, 34, 40)
    scoop(cv, cx, cy, 21, colour)


def seagull(cv):
    # Tail, raised wing, body, head -- looking right, at the snowman.
    cv.outlined_polygon([(368, 252), (402, 268), (364, 288), (392, 272)],
                        (225, 238, 246), BROWN, 4)
    # Swept-back raised wing with feather lines.
    cv.outlined_polygon([(392, 268), (408, 232), (442, 204), (472, 200),
                         (466, 222), (440, 252), (416, 274)], WHITE, BROWN, 5)
    cv.polyline([(420, 244), (452, 214)], 4, (180, 205, 220))
    cv.polyline([(432, 258), (460, 230)], 4, (180, 205, 220))
    cv.outlined_ellipse(428, 272, 64, 33, WHITE, BROWN, 5)
    cv.ellipse(420, 276, 40, 19, (222, 238, 247))            # folded wing
    cv.arc(420, 272, 40, 19, 15, 165, 4, (160, 195, 215))
    cv.outlined_ellipse(482, 240, 28, 27, WHITE, BROWN, 5)   # head
    cv.outlined_polygon([(503, 234), (540, 248), (502, 256)],
                        ORANGE, BROWN, 4)                    # beak
    cv.disc(488, 234, 5.5, BLACK)
    cv.disc(490, 232, 2, WHITE)
    cv.arc(472, 222, 14, 9, 200, 330, 4, BROWN)              # brow


def cart(cv):
    # Ground shadow
    cv.ellipse(208, 782, 150, 24, (232, 192, 118))
    # Umbrella pole (behind the cart body)
    cv.line(200, 300, 200, 700, 11, (120, 85, 60))
    cv.line(200, 300, 200, 700, 5, (165, 125, 90))
    # Striped umbrella: alternating red / white wedges.
    apex = (200, 292)
    base_y, x0, x1, segs = 430, 65, 335, 8
    for i in range(segs):
        xa = x0 + (x1 - x0) * i / segs
        xb = x0 + (x1 - x0) * (i + 1) / segs
        colour = RED if i % 2 == 0 else WHITE
        cv.polygon([apex, (xa, base_y), (xb, base_y)], colour)
        cv.ellipse((xa + xb) / 2.0, base_y, (xb - xa) / 2.0, 15, colour)
    for i in range(segs + 1):
        xa = x0 + (x1 - x0) * i / segs
        cv.line(apex[0], apex[1], xa, base_y, 4, BROWN)
    for i in range(segs):
        xa = x0 + (x1 - x0) * i / segs
        xb = x0 + (x1 - x0) * (i + 1) / segs
        cv.arc((xa + xb) / 2.0, base_y, (xb - xa) / 2.0, 15, 0, 180, 4, BROWN)
    cv.outlined_ellipse(200, 284, 13, 13, RED, BROWN, 4)     # finial

    # Cart body
    cv.outlined_rounded_rect(95, 560, 315, 742, 22, CREAM, BROWN, 6)
    cv.rounded_rect(101, 566, 309, 616, 18, TEAL)            # top band
    cv.rect(101, 596, 309, 616, TEAL)
    for i in range(6):                                       # band dots
        cv.disc(128 + i * 32, 591, 6, WHITE)
    cv.outlined_rounded_rect(82, 540, 328, 566, 12, RED, BROWN, 5)  # counter
    # Display window with four pastel cones
    cv.outlined_rounded_rect(116, 628, 294, 706, 14, (196, 238, 248),
                             BROWN, 5)
    for cx, colour in ((142, PINK), (188, MINT), (234, YELLOW), (276, PURPLE)):
        mini_cone(cv, cx, 652, colour)
    cv.line(262, 638, 288, 668, 6, WHITE)                    # glass glint
    # Lower panel stripes
    for i in range(7):
        cv.rect(122 + i * 26, 714, 134 + i * 26, 734,
                PINK if i % 2 == 0 else LIGHT_PINK)
    # Wheels
    for cx in (148, 268):
        cv.outlined_ellipse(cx, 756, 27, 27, (70, 58, 52), BROWN, 5)
        cv.disc(cx, 756, 9, CREAM)
        for a in (20, 110, 200, 290):
            rad = math.radians(a)
            cv.line(cx, 756, cx + 20 * math.cos(rad),
                    756 + 20 * math.sin(rad), 4, CREAM)

    # Big pink cone sign at the cart's right edge, with a cherry.
    cone(cv, 357, 508, 74, 82)
    scoop(cv, 357, 474, 43, PINK)
    cv.arc(357, 438, 16, 18, 250, 350, 5, (90, 140, 70))     # cherry stem
    cv.outlined_ellipse(357, 442, 15, 15, DARK_RED, BROWN, 4)
    cv.disc(351, 436, 4.5, WHITE)


def snowman(cv):
    # Melt puddle
    cv.outlined_ellipse(650, 888, 252, 58, PALE_BLUE, (90, 170, 210), 5)
    cv.ellipse(560, 878, 120, 26, (205, 240, 252))
    cv.arc(650, 888, 205, 42, 25, 155, 4, WHITE)
    cv.arc(650, 888, 150, 30, 35, 145, 4, (120, 195, 230))

    # Slumped body: a parametric blob, wider and flatter at the bottom.
    body = []
    for i in range(72):
        a = 2.0 * math.pi * i / 72
        s, c = math.sin(a), math.cos(a)
        rx = 188 + 26 * max(0.0, s)
        ry = 182 - 14 * max(0.0, s)
        body.append((650 + rx * c, 722 + ry * s))
    cv.polygon(body, WHITE)
    cv.ellipse(548, 742, 52, 128, SNOW_SHADE)                # cool shade
    cv.ellipse(762, 756, 34, 96, (255, 240, 226))            # warm bounce
    cv.polyline(body, 7, BROWN, closed=True)

    # Head
    cv.outlined_ellipse(655, 432, 138, 135, WHITE, BROWN, 7)
    cv.ellipse(562, 452, 34, 86, SNOW_SHADE)
    cv.arc(655, 512, 82, 40, 35, 145, 6, SNOW_SHADE)         # chin shade

    # ---- vendor outfit ---------------------------------------------
    # Apron straps and coal buttons above the apron.
    cv.line(575, 640, 618, 578, 13, PINK)
    cv.line(735, 640, 692, 578, 13, PINK)
    cv.disc(655, 592, 11, BLACK)
    cv.disc(655, 620, 11, BLACK)
    cv.disc(651, 588, 3.5, WHITE)
    cv.disc(651, 616, 3.5, WHITE)
    # Striped apron trapezoid.
    top_l, top_r, bot_l, bot_r = 548, 762, 518, 792
    apron_top, apron_bot = 640, 848
    cv.polygon([(top_l, apron_top), (top_r, apron_top),
                (bot_r, apron_bot), (bot_l, apron_bot)], WHITE)
    stripes = 7
    for i in range(stripes):
        if i % 2 == 1:
            continue
        f0, f1 = i / stripes, (i + 1) / stripes
        cv.polygon([(top_l + (top_r - top_l) * f0, apron_top),
                    (top_l + (top_r - top_l) * f1, apron_top),
                    (bot_l + (bot_r - bot_l) * f1, apron_bot),
                    (bot_l + (bot_r - bot_l) * f0, apron_bot)], PINK)
    cv.polyline([(top_l, apron_top), (top_r, apron_top),
                 (bot_r, apron_bot), (bot_l, apron_bot)], 6, BROWN,
                closed=True)
    cv.line(542, 706, 768, 706, 10, DARK_RED)                # waist band
    # Pocket with a mini cone badge.
    cv.outlined_rounded_rect(608, 748, 702, 820, 14, WHITE, DARK_RED, 5)
    mini_cone(cv, 655, 772, MINT)

    # Tall paper vendor cap, tilted, with a red band.
    cap = [(572, 334), (588, 256), (612, 240), (742, 214),
           (758, 228), (742, 306)]
    cv.outlined_polygon(cap, WHITE, BROWN, 6)
    for f in (0.22, 0.45, 0.68):                             # paper pleats
        x_bot = 572 + (742 - 572) * f
        y_bot = 334 + (306 - 334) * f
        x_top = 596 + (750 - 596) * f
        y_top = 248 + (222 - 248) * f
        cv.line(x_bot, y_bot - 24, x_top, y_top + 8, 4, (190, 220, 238))
    cv.polygon([(572, 334), (742, 306), (745, 280), (575, 308)], RED)
    cv.polyline([(572, 334), (742, 306)], 5, BROWN)
    cv.polyline([(575, 308), (745, 280)], 5, BROWN)
    for i in range(5):                                       # band dots
        f = 0.12 + i * 0.19
        cv.disc(575 + 170 * f, 321 - 28 * f, 5, WHITE)
    cv.outlined_ellipse(672, 222, 12, 12, RED, BROWN, 4)     # cap button

    # ---- face: worried but brave ------------------------------------
    cv.ellipse(552, 472, 30, 19, LIGHT_PINK)                 # cheeks
    cv.ellipse(742, 486, 28, 18, LIGHT_PINK)
    for cx, cy in ((605, 406), (702, 398)):                 # big eyes
        cv.outlined_ellipse(cx, cy, 31, 39, WHITE, BROWN, 5)
    for cx, cy in ((618, 388), (715, 380)):                 # pupils up-right
        cv.disc(cx, cy, 14, BLACK)
        cv.disc(cx - 5, cy - 6, 5, WHITE)
        cv.disc(cx + 5, cy + 6, 2.5, WHITE)
    cv.line(568, 362, 634, 338, 9, BROWN)                    # worried brows
    cv.line(676, 336, 742, 360, 9, BROWN)
    # Carrot nose pointing right and up.
    cv.outlined_polygon([(648, 428), (660, 472), (782, 404)],
                        ORANGE, BROWN, 5)
    cv.line(682, 430, 690, 452, 4, (205, 100, 25))
    cv.line(716, 420, 722, 438, 4, (205, 100, 25))
    cv.line(746, 412, 750, 426, 4, (205, 100, 25))
    # Brave wide smile.
    cv.arc(632, 462, 78, 58, 22, 158, 8, BROWN)
    cv.arc(632, 462, 58, 42, 35, 145, 5, (215, 120, 130))

    # ---- melting gags ------------------------------------------------
    teardrop(cv, 522, 486, 36, 62)                           # head left
    teardrop(cv, 790, 500, 34, 58)                           # head right
    teardrop(cv, 596, 574, 30, 52)                           # chin
    teardrop(cv, 466, 716, 34, 60)                           # body left
    teardrop(cv, 842, 730, 32, 56)                           # body right
    # Sweat / melt drops flying off his head, with motion arcs.
    teardrop(cv, 542, 322, 28, 46)
    teardrop(cv, 818, 306, 30, 50)
    teardrop(cv, 852, 392, 26, 44)
    cv.arc(542, 322, 32, 38, 150, 235, 4, MELT_BLUE)
    cv.arc(818, 306, 34, 40, 305, 30, 4, MELT_BLUE)

    # ---- stick arms ---------------------------------------------------
    # Left arm raised, waving cheerfully toward the cart.
    cv.line(492, 668, 428, 538, 14, (120, 82, 52))
    for dx, dy in ((-26, -36), (2, -48), (28, -34)):
        cv.line(428, 538, 428 + dx, 538 + dy, 9, (120, 82, 52))
    # Right arm extended, serving the viewer a mint cone.
    cv.line(812, 672, 904, 600, 14, (120, 82, 52))
    cone(cv, 932, 560, 66, 88)
    scoop(cv, 932, 530, 37, MINT)
    teardrop(cv, 972, 592, 24, 42)                           # scoop dripping
    # Twig fingers wrapped around the front of the cone.
    for tx, ty in ((938, 584), (940, 606), (934, 628)):
        cv.line(904, 600, tx, ty, 8, (120, 82, 52))


def crab(cv, cx, cy):
    # Legs
    for s in (-1, 1):
        for dy in (2, 20):
            cv.line(cx + s * 46, cy + dy, cx + s * 78, cy + dy + 16,
                    8, DARK_RED)
    # Claws held up
    for s in (-1, 1):
        cv.line(cx + s * 40, cy - 8, cx + s * 58, cy - 44, 11, RED)
        cv.outlined_ellipse(cx + s * 62, cy - 62, 27, 30, RED, BROWN, 5)
        cv.polygon([(cx + s * 62, cy - 92), (cx + s * 88, cy - 70),
                    (cx + s * 60, cy - 58)], (247, 214, 140))
        cv.arc(cx + s * 62, cy - 62, 27, 30, 0, 360, 4, BROWN)
    # Body
    cv.outlined_ellipse(cx, cy, 54, 38, RED, BROWN, 6)
    cv.ellipse(cx, cy + 14, 36, 18, (255, 150, 130))
    # Eye stalks + cool black sunglasses
    cv.line(cx - 20, cy - 32, cx - 22, cy - 56, 7, DARK_RED)
    cv.line(cx + 20, cy - 32, cx + 22, cy - 56, 7, DARK_RED)
    cv.outlined_rounded_rect(cx - 46, cy - 74, cx - 4, cy - 44, 10,
                             BLACK, BROWN, 4)
    cv.outlined_rounded_rect(cx + 4, cy - 74, cx + 46, cy - 44, 10,
                             BLACK, BROWN, 4)
    cv.line(cx - 4, cy - 62, cx + 4, cy - 62, 6, BLACK)
    cv.line(cx - 38, cy - 68, cx - 24, cy - 50, 5, WHITE)    # glints
    cv.line(cx + 12, cy - 68, cx + 26, cy - 50, 5, WHITE)
    cv.arc(cx, cy + 2, 22, 16, 20, 160, 6, BROWN)            # smile
    cv.ellipse(cx - 34, cy + 8, 11, 7, LIGHT_PINK)
    cv.ellipse(cx + 34, cy + 8, 11, 7, LIGHT_PINK)


def starfish(cv, cx, cy, r):
    pts = []
    for i in range(10):
        a = math.radians(-90 + i * 36)
        rad = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    cv.outlined_polygon(pts, ORANGE, BROWN, 4)
    cv.disc(cx, cy, 5, (255, 210, 150))
    for i in range(5):
        a = math.radians(-90 + i * 72)
        cv.disc(cx + r * 0.55 * math.cos(a), cy + r * 0.55 * math.sin(a),
                3.5, (255, 210, 150))


def draw_scene(cv):
    rng = random.Random(68)

    # Sky, sea, sand
    gradient_band(cv, 0, 472, (90, 180, 240), (160, 220, 230))
    cloud(cv, 185, 112, 1.0)
    cloud(cv, 478, 76, 0.72)
    sun(cv, 855, 150, 105)

    gradient_band(cv, 470, 642, (32, 162, 202), (20, 132, 184))
    for cx, cy, rx in ((120, 512, 46), (300, 548, 58), (520, 506, 50),
                       (720, 552, 62), (905, 512, 48), (200, 596, 52),
                       (620, 600, 56), (850, 596, 44)):
        cv.arc(cx, cy, rx, 15, 15, 165, 6, (190, 238, 248))  # wave crests
    cv.arc(512, 474, 520, 16, 5, 175, 7, WHITE)             # foam line

    gradient_band(cv, 630, 1024, (247, 214, 140), (240, 198, 118))
    cv.ellipse(90, 1010, 260, 70, (252, 228, 168))           # dunes
    cv.ellipse(950, 1022, 240, 64, (252, 228, 168))
    cv.arc(512, 636, 520, 18, 8, 172, 8, WHITE)              # shoreline foam
    for _ in range(220):                                     # speckles
        x = rng.uniform(8, 1016)
        y = rng.uniform(652, 1014)
        r = rng.uniform(1.6, 3.6)
        cv.ellipse(x, y, r * 1.7, r,
                   rng.choice([(232, 188, 110), (255, 232, 178),
                               (224, 176, 100)]))

    seagull(cv)
    cart(cv)
    snowman(cv)
    crab(cv, 905, 892)
    starfish(cv, 92, 924, 42)
    # Shells
    cv.outlined_ellipse(212, 962, 26, 18, LIGHT_PINK, BROWN, 4)
    cv.arc(212, 962, 16, 11, 180, 360, 3.5, PINK)
    cv.outlined_ellipse(402, 972, 20, 14, (255, 238, 200), BROWN, 4)
    cv.arc(402, 972, 12, 8, 180, 360, 3.5, TAN)


# ----------------------------------------------------------------------
# Output: box downsample + hand-written PNG encoder
# ----------------------------------------------------------------------

def downsample(buf):
    """Average each SSxSS block; returns rows of RGB bytes."""
    rows = []
    stride = W * 3
    for y in range(SIZE):
        top = (y * SS) * stride
        bottom = top + stride
        row = bytearray(SIZE * 3)
        for x in range(SIZE):
            i = top + x * SS * 3
            j = bottom + x * SS * 3
            o = x * 3
            row[o] = (buf[i] + buf[i + 3] + buf[j] + buf[j + 3] + 2) >> 2
            row[o + 1] = (buf[i + 1] + buf[i + 4] + buf[j + 1] + buf[j + 4] + 2) >> 2
            row[o + 2] = (buf[i + 2] + buf[i + 5] + buf[j + 2] + buf[j + 5] + 2) >> 2
        rows.append(bytes(row))
    return rows


def png_bytes(rows):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    raw = b"".join(b"\x00" + row for row in rows)            # filter 0 rows
    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


def main():
    cv = Canvas()
    draw_scene(cv)
    data = png_bytes(downsample(cv.buf))
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "entry.png"), "wb") as fh:
        fh.write(data)


if __name__ == "__main__":
    main()
