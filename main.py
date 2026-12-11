#!/usr/bin/env python3
"""The Fridge at 3 A.M. -- one pickle squeezes itself out of its own jar.

Stdlib only. Draws a single 1024x1024 PNG to /output/entry.png
(or to a path given as argv[1], for local preview).
Rendered at 2x and box-downscaled for anti-aliasing.
"""
import math
import os
import struct
import sys
import zlib

W = H = 1024
SS = 2  # supersampling factor


def hx(s):
    return (int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16))


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    # -- low level -----------------------------------------------------
    def _span(self, y, x0, x1, color, alpha=1.0):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, int(x0))
        x1 = min(self.w - 1, int(x1))
        if x1 < x0:
            return
        row = y * self.w * 3
        if alpha >= 1.0:
            seg = bytes(color) * (x1 - x0 + 1)
            self.px[row + x0 * 3: row + (x1 + 1) * 3] = seg
        else:
            ia = 1.0 - alpha
            r, g, b = color
            px = self.px
            i = row + x0 * 3
            for _ in range(x0, x1 + 1):
                px[i] = int(px[i] * ia + r * alpha)
                px[i + 1] = int(px[i + 1] * ia + g * alpha)
                px[i + 2] = int(px[i + 2] * ia + b * alpha)
                i += 3

    def vgradient(self, top, bottom):
        for y in range(self.h):
            t = y / (self.h - 1)
            c = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
            self._span(y, 0, self.w - 1, c)

    # -- shapes (coordinates in final 1024 space, scaled by SS) --------
    def rect(self, x0, y0, x1, y1, color, alpha=1.0):
        for y in range(int(y0 * SS), int(y1 * SS)):
            self._span(y, x0 * SS, x1 * SS, color, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=1.0, rot=0.0):
        if rot:
            pts = [(cx + rx * math.cos(a) * math.cos(rot)
                    - ry * math.sin(a) * math.sin(rot),
                    cy + rx * math.cos(a) * math.sin(rot)
                    + ry * math.sin(a) * math.cos(rot))
                   for a in [i * math.tau / 72 for i in range(72)]]
            self.polygon(pts, color, alpha)
            return
        y0, y1 = int((cy - ry) * SS), int((cy + ry) * SS)
        for y in range(y0, y1 + 1):
            dy = (y / SS - cy) / ry
            if abs(dy) > 1:
                continue
            dx = rx * math.sqrt(1 - dy * dy)
            self._span(y, (cx - dx) * SS, (cx + dx) * SS, color, alpha)

    def polygon(self, pts, color, alpha=1.0):
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys) * SS), int(max(ys) * SS)
        n = len(pts)
        for y in range(y0, y1 + 1):
            fy = y / SS
            xs = []
            for i in range(n):
                x_a, y_a = pts[i]
                x_b, y_b = pts[(i + 1) % n]
                if (y_a <= fy < y_b) or (y_b <= fy < y_a):
                    xs.append(x_a + (fy - y_a) * (x_b - x_a) / (y_b - y_a))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._span(y, xs[i] * SS, xs[i + 1] * SS, color, alpha)

    def rounded_rect(self, x0, y0, x1, y1, r, color, alpha=1.0):
        for y in range(int(y0 * SS), int(y1 * SS) + 1):
            fy = y / SS
            if fy < y0 + r:
                dy = (y0 + r - fy) / r
                inset = r - r * math.sqrt(max(0.0, 1 - dy * dy))
            elif fy > y1 - r:
                dy = (fy - (y1 - r)) / r
                inset = r - r * math.sqrt(max(0.0, 1 - dy * dy))
            else:
                inset = 0
            self._span(y, (x0 + inset) * SS, (x1 - inset) * SS, color, alpha)

    def thick_line(self, p0, p1, width, color, alpha=1.0):
        dist = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        steps = max(2, int(dist / max(2.0, width * 0.35)))
        for i in range(steps + 1):
            t = i / steps
            self.ellipse(p0[0] + (p1[0] - p0[0]) * t,
                          p0[1] + (p1[1] - p0[1]) * t,
                          width / 2, width / 2, color, alpha)

    def polyline(self, pts, width, color, alpha=1.0, close=False):
        seq = list(pts) + ([pts[0]] if close else [])
        for a, b in zip(seq, seq[1:]):
            self.thick_line(a, b, width, color, alpha)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color, alpha=1.0):
        steps = max(8, int(abs(a1 - a0) * max(rx, ry) / 6))
        pts = [(cx + rx * math.cos(a0 + (a1 - a0) * i / steps),
                cy + ry * math.sin(a0 + (a1 - a0) * i / steps))
               for i in range(steps + 1)]
        self.polyline(pts, width, color, alpha)

    def teardrop(self, cx, cy, r, angle, color, alpha=1.0):
        """Drop with round end at (cx,cy), tip pointing along angle."""
        tip = (cx + math.cos(angle) * r * 2.1, cy + math.sin(angle) * r * 2.1)
        side = angle + math.pi / 2
        p1 = (cx + math.cos(side) * r * 0.85, cy + math.sin(side) * r * 0.85)
        p2 = (cx - math.cos(side) * r * 0.85, cy - math.sin(side) * r * 0.85)
        self.polygon([tip, p1, p2], color, alpha)
        self.ellipse(cx, cy, r, r, color, alpha)


def downscale(canvas):
    """Box-downscale SS x SS -> 1024x1024 RGB bytes."""
    src, sw = canvas.px, canvas.w
    out = bytearray(W * H * 3)
    n = SS * SS
    for y in range(H):
        base_src = y * SS * sw * 3
        base_out = y * W * 3
        for x in range(W):
            i = base_src + x * SS * 3
            j = base_out + x * 3
            r = g = b = 0
            for dy in range(SS):
                k = i + dy * sw * 3
                for _ in range(SS):
                    r += src[k]
                    g += src[k + 1]
                    b += src[k + 2]
                    k += 3
            out[j] = r // n
            out[j + 1] = g // n
            out[j + 2] = b // n
    return bytes(out)


def write_png(path, rgb):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + rgb[y * W * 3:(y + 1) * W * 3] for y in range(H))
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)


# ----------------------------------------------------------------------
def draw():
    c = Canvas(W * SS, H * SS)

    # Fridge interior: deep teal night, lighter toward the lamp.
    c.vgradient(hx("#123a4d"), hx("#050f18"))
    # Back-wall panel seams, barely there.
    for x in (170, 854):
        c.rect(x, 0, x + 5, 900, hx("#0a2838"))
    # Lamp glow cone from top centre.
    c.polygon([(430, 0), (594, 0), (900, 900), (124, 900)],
              hx("#bfe8f2"), alpha=0.10)
    c.polygon([(462, 0), (562, 0), (790, 900), (234, 900)],
              hx("#d8f4fa"), alpha=0.10)
    # The little fridge lamp itself.
    c.rounded_rect(446, 10, 578, 52, 16, hx("#2b5a72"))
    c.rounded_rect(458, 18, 566, 46, 13, hx("#f4feff"))

    # Edge silhouettes: a bottle left, a carton right (fridge context).
    c.rounded_rect(28, 470, 128, 892, 26, hx("#0e2f45"))
    c.rect(62, 398, 96, 486, hx("#0e2f45"))
    c.rounded_rect(60, 380, 98, 408, 8, hx("#16405a"))
    c.polygon([(902, 892), (902, 566), (926, 512), (978, 512), (1002, 566),
               (1002, 892)], hx("#0e2f45"))
    c.polyline([(902, 566), (1002, 566)], 6, hx("#16405a"))

    # Shelf the jar stands on.
    c.rect(0, 888, 1024, 1024, hx("#081a28"))
    c.rect(0, 880, 1024, 894, hx("#9fd4e2"))
    c.rect(0, 894, 1024, 904, hx("#2b5a72"))
    c.ellipse(512, 902, 350, 26, hx("#000000"), alpha=0.45)

    # --- The two small pickles still inside the jar (drawn first) -----
    def small_pickle(cx, cy, tilt, look):
        pts = []
        for i in range(25):
            a = i / 24 * math.tau
            x = math.sin(a) * 48
            y = -math.cos(a) * 130
            pts.append((cx + x * math.cos(tilt) - y * math.sin(tilt),
                        cy + x * math.sin(tilt) + y * math.cos(tilt)))
        c.polygon(pts, hx("#4c942c"))
        c.polyline(pts, 7, hx("#1e4d14"), close=True)
        ex, ey = cx + look * 6, cy - 52
        for s in (-1, 1):
            c.ellipse(ex + s * 19, ey, 15, 18, hx("#ffffff"))
            c.ellipse(ex + s * 19 + look * 4, ey - 8, 7, 8, hx("#14240e"))
        c.ellipse(cx, cy - 8, 11, 15, hx("#14240e"))  # alarmed O mouth


    # --- Hero pickle: one silhouette, bulging both sides of the neck -
    # (y, half-width, centre-x) profile, top to bottom.
    # Pinched waist (half-width 68) exactly at the narrow rim (y~502),
    # bulging hard just above (140) and below (150) it; the whole pickle
    # leans left at the top, against the jar's tilt.
    profile = [
        (112, 6, 462), (136, 80, 464), (178, 130, 468), (240, 154, 474),
        (320, 160, 481), (392, 154, 487), (424, 146, 491), (452, 118, 495),
        (478, 82, 499), (498, 68, 501), (512, 68, 502), (532, 88, 504),
        (560, 128, 507), (610, 144, 510), (690, 140, 512), (770, 116, 513),
        (826, 72, 514), (852, 32, 514),
        (862, 8, 514),
    ]
    # Smooth the profile with a Catmull-Rom-ish pass.
    smooth = []
    for i in range(len(profile) - 1):
        p0 = profile[max(0, i - 1)]
        p1, p2 = profile[i], profile[i + 1]
        p3 = profile[min(len(profile) - 1, i + 2)]
        for s in range(10):
            t = s / 10
            vals = []
            for k in range(3):
                vals.append(0.5 * ((2 * p1[k]) + (-p0[k] + p2[k]) * t
                                   + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t * t
                                   + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t ** 3))
            smooth.append(tuple(vals))
    smooth.append(profile[-1])
    left = [(cx - hw, y) for y, hw, cx in smooth]
    right = [(cx + hw, y) for y, hw, cx in reversed(smooth)]
    body = left + right
    c.polygon(body, hx("#5da832"))
    # Right-side shading + left highlight, clipped roughly by the profile.
    shade = [(cx + hw * 0.35, y) for y, hw, cx in smooth] + right
    c.polygon(shade, hx("#2f6218"), alpha=0.34)
    shine = [(cx - hw * 0.78, y) for y, hw, cx in smooth if 150 < y < 470]
    shine += [(cx - hw * 0.30, y) for y, hw, cx in reversed(smooth)
              if 150 < y < 470]
    c.polygon(shine, hx("#b9e784"), alpha=0.32)
    c.polyline(body, 11, hx("#1e4d14"), close=True)
    # Pickle bumps.
    for bx, by, br in [(380, 210, 13), (580, 196, 12), (594, 330, 14),
                       (366, 356, 12), (574, 448, 11),
                       (404, 640, 13), (618, 700, 12), (470, 790, 12)]:
        c.ellipse(bx, by, br, br * 0.8, hx("#8fd14f"))
        c.ellipse(bx - 3, by - 3, br * 0.45, br * 0.35, hx("#d6f2a8"))

    # --- Jar glass + brine over the lower body -------------------------
    # The jar tilts a few degrees against the lid's flight: its mouth,
    # shoulders and label all slope down to the right.
    # Brine tint inside the jar body (kept light so the lower body stays
    # pickle-green, not a pale apron).
    c.rounded_rect(252, 536, 772, 888, 48, hx("#d7e35c"), alpha=0.16)
    c.rounded_rect(252, 536, 772, 888, 48, hx("#f2f7b0"), alpha=0.05)
    c.polygon([(252, 640), (300, 566), (433, 520), (577, 534), (724, 572),
               (772, 640)], hx("#d7e35c"), alpha=0.07)
    # Restore the lower body's own green over the brine tint, so it reads
    # as the same pickle bulging below the pinch.
    lower_fill = [(cx - hw, y) for y, hw, cx in smooth if y > 500]
    lower_fill += [(cx + hw, y) for y, hw, cx in reversed(smooth) if y > 500]
    c.polygon(lower_fill, hx("#5da832"), alpha=0.82)
    lower_shade = [(cx + hw * 0.35, y) for y, hw, cx in smooth if y > 500]
    lower_shade += [(cx + hw, y) for y, hw, cx in reversed(smooth) if y > 500]
    c.polygon(lower_shade, hx("#2f6218"), alpha=0.30)
    # Roommates, squished against the glass, watching the escape.
    small_pickle(334, 716, -0.14, 1)
    small_pickle(690, 728, 0.05, -1)
    # Bubbles rising in the brine.
    for bx, by, br in [(292, 836, 12), (734, 836, 12),
                       (430, 852, 10), (596, 852, 9)]:
        c.ellipse(bx, by, br, br, hx("#ffffff"), alpha=0.35)
    # Jar shoulders + narrow neck (mouth only 144 wide, tilted).
    c.polygon([(252, 652), (304, 574), (433, 533), (577, 547), (720, 580),
               (772, 652)], hx("#cfeef5"), alpha=0.16)
    c.polygon([(433, 495), (577, 509), (577, 547), (433, 533)],
              hx("#cfeef5"), alpha=0.16)
    # Glass outline.
    jar_outline = [(433, 495), (433, 533), (330, 562), (268, 616),
                   (252, 680), (252, 820), (276, 868), (324, 888),
                   (700, 888), (748, 868), (772, 820), (772, 680),
                   (756, 616), (700, 566), (577, 547), (577, 509)]
    c.polyline(jar_outline, 13, hx("#bfe6ef"))
    c.polyline(jar_outline, 5, hx("#eafcff"))
    # Narrow rim the pickle is wedged in, tilted with the jar: back edge,
    # pinch creases where the waist is squeezed, then the front lip.
    rim_cx, rim_cy, rim_rx, rim_ry, rim_tilt = 505, 502, 74, 24, 0.09

    def rim_pts(a0, a1):
        pts = []
        for i in range(25):
            a = a0 + (a1 - a0) * i / 24
            x, y = math.cos(a) * rim_rx, math.sin(a) * rim_ry
            pts.append((rim_cx + x * math.cos(rim_tilt) - y * math.sin(rim_tilt),
                        rim_cy + x * math.sin(rim_tilt) + y * math.cos(rim_tilt)))
        return pts

    c.polyline(rim_pts(math.pi, math.tau), 13, hx("#9fc9d6"))
    # Squeeze folds: creases above and below the pinch on both sides.
    for s in (-1, 1):
        c.arc(502 + s * 44, 472, 24, 12,
              math.pi * (0.05 if s < 0 else 0.6),
              math.pi * (0.4 if s < 0 else 0.95), 8, hx("#2f6218"))
        c.arc(504 + s * 50, 538, 28, 13,
              math.pi * (1.05 if s < 0 else 1.6),
              math.pi * (1.4 if s < 0 else 1.95), 8, hx("#2f6218"))
    c.polyline(rim_pts(0, math.pi), 16, hx("#dff6fb"))
    # Re-trace the concave waist silhouette over the glass, so the pinch
    # itself is the darkest, clearest line in the middle of the image.
    for s in (-1, 1):
        for y_lo, y_hi in ((438, 500), (528, 574)):
            waist = [(cx + s * hw, y) for y, hw, cx in smooth
                     if y_lo < y < y_hi]
            c.polyline(waist, 11, hx("#1e4d14"))
    c.polyline(rim_pts(0, math.pi), 6, hx("#ffffff"))
    for s in (-1, 1):
        ex = rim_cx + s * rim_rx * math.cos(rim_tilt)
        ey = rim_cy + s * rim_rx * math.sin(rim_tilt)
        c.ellipse(ex, ey, 13, 13, hx("#dff6fb"))
    # Redraw the lower body's outline over the brine tint.
    lower = [(cx - hw, y) for y, hw, cx in smooth if y > 520]
    lower += [(cx + hw, y) for y, hw, cx in reversed(smooth) if y > 520]
    c.polyline(lower, 9, hx("#2f6218"), alpha=0.65)
    # Long glass highlight.
    c.rounded_rect(282, 620, 312, 846, 15, hx("#ffffff"), alpha=0.28)
    c.rounded_rect(716, 640, 734, 820, 9, hx("#ffffff"), alpha=0.18)
    # Blank cream label with a pickle icon (no text), skewed with the jar.
    label = [(436, 720), (588, 732), (604, 748), (604, 830), (588, 846),
             (436, 834), (420, 818), (420, 736)]
    c.polygon(label, hx("#f7ecc8"))
    c.polyline(label, 6, hx("#c9a95e"), close=True)
    c.ellipse(512, 784, 30, 44, hx("#5da832"), rot=0.45)
    c.ellipse(502, 766, 9, 20, hx("#b9e784"), rot=0.45)

    # --- Arms braced on the rim, pushing -------------------------------
    for s in (-1, 1):
        shoulder = (490 + s * 118, 420)
        elbow = (495 + s * 208, 466)
        # Hands brace on the jar shoulders just outside the rim ends, so
        # they never cover the pinched waist itself.
        hand = (402, 512) if s < 0 else (608, 526)
        c.polyline([shoulder, elbow, hand], 42, hx("#1e4d14"))
        c.polyline([shoulder, elbow, hand], 30, hx("#5da832"))
        # Mitten hand pressed on the shoulder, three finger bumps.
        c.ellipse(hand[0], hand[1], 34, 28, hx("#1e4d14"))
        c.ellipse(hand[0], hand[1] - 3, 29, 23, hx("#5da832"))
        for f in (-1, 0, 1):
            fx = hand[0] + f * 21
            c.ellipse(fx, hand[1] + 16, 14, 17, hx("#5da832"))
            c.arc(fx, hand[1] + 16, 14, 17, 0, math.pi, 5, hx("#1e4d14"))

    # --- Face: maximum strain ------------------------------------------
    # Puffed cheeks.
    c.ellipse(387, 374, 36, 29, hx("#ef8f7d"), alpha=0.72)
    c.ellipse(581, 374, 36, 29, hx("#ef8f7d"), alpha=0.72)
    # Bulging eyes, pupils straining up toward freedom.
    for s in (-1, 1):
        ex = 484 + s * 66
        c.ellipse(ex, 262, 47, 58, hx("#1e4d14"))
        c.ellipse(ex, 262, 42, 53, hx("#ffffff"))
        c.ellipse(ex + s * 4, 240, 19, 23, hx("#14240e"))
        c.ellipse(ex + s * 4 - 6, 232, 7, 8, hx("#ffffff"))
        # Eyebrow slammed down toward the middle.
        c.thick_line((ex + s * 54, 182), (ex - s * 42, 212), 20, hx("#1e4d14"))
    # Forehead strain creases.
    c.arc(484, 176, 62, 30, math.pi * 1.15, math.pi * 1.85, 8, hx("#2f6218"))
    # Gritted teeth.
    c.rounded_rect(415, 348, 553, 416, 26, hx("#14240e"))
    c.rounded_rect(423, 356, 545, 408, 20, hx("#ffffff"))
    for tx in (463, 505):
        c.rect(tx - 3, 358, tx + 3, 406, hx("#14240e"))
    c.rect(425, 379, 543, 385, hx("#14240e"))
    # Chin wobble line.
    c.arc(484, 420, 46, 22, math.pi * 0.15, math.pi * 0.85, 7, hx("#2f6218"))

    # Sweat / effort drops flying off the head.
    for dx, dy, dr, ang in [(330, 190, 17, -2.5), (296, 300, 14, -3.0),
                            (690, 330, 14, -0.15)]:
        c.teardrop(dx, dy, dr, ang, hx("#aee6f5"))
        c.ellipse(dx - 4, dy - 4, dr * 0.35, dr * 0.35, hx("#ffffff"))

    # --- Brine splash around the neck: big burst on the left lip, -----
    # only a dribble on the right, as if it just erupted out.
    for dx, dy, dr, ang in [(306, 528, 20, -2.7), (344, 568, 14, -2.2),
                            (706, 552, 10, -0.45)]:
        c.teardrop(dx, dy, dr, ang, hx("#e3ee7a"))
    for dx, dy, dr in [(272, 490, 11), (366, 592, 9), (292, 572, 8),
                       (730, 518, 6), (672, 574, 6)]:
        c.ellipse(dx, dy, dr, dr, hx("#e3ee7a"))

    # --- The lid, popped clean off --------------------------------------
    # Speed lines trailing the lid back toward the jar mouth.
    for lx, ly, ln in [(668, 204, 56), (660, 244, 44), (684, 164, 40)]:
        c.thick_line((lx, ly), (lx + ln, ly - ln * 0.42), 9,
                     hx("#bfe6ef"), alpha=0.75)
    lid_cx, lid_cy, rot = 788, 168, -0.42
    # Lid side band then top face.
    band = []
    for a in [i * math.tau / 48 for i in range(48)]:
        x, y = math.cos(a) * 104, math.sin(a) * 38 + 12
        band.append((lid_cx + x * math.cos(rot) - y * math.sin(rot),
                     lid_cy + x * math.sin(rot) + y * math.cos(rot)))
    c.polygon(band, hx("#a8231a"))
    # Short ridges on the lid band so it reads as a jar lid, not a brush.
    for i in range(13):
        a = math.pi * (0.08 + 0.84 * i / 12)
        x0, y0 = math.cos(a) * 100, math.sin(a) * 34 + 6
        x1, y1 = math.cos(a) * 100, math.sin(a) * 34 + 20
        p0 = (lid_cx + x0 * math.cos(rot) - y0 * math.sin(rot),
              lid_cy + x0 * math.sin(rot) + y0 * math.cos(rot))
        p1 = (lid_cx + x1 * math.cos(rot) - y1 * math.sin(rot),
              lid_cy + x1 * math.sin(rot) + y1 * math.cos(rot))
        c.thick_line(p0, p1, 6, hx("#7e1a12"))
    c.ellipse(lid_cx, lid_cy, 104, 40, hx("#e0473a"), rot=rot)
    # Inner rim ring, so the top face reads as a screw lid at thumbnail.
    c.ellipse(lid_cx, lid_cy, 90, 33, hx("#b02a20"), rot=rot)
    c.ellipse(lid_cx, lid_cy, 79, 27, hx("#f0665a"), rot=rot)
    c.ellipse(lid_cx, lid_cy, 60, 19, hx("#e0473a"), rot=rot)
    c.ellipse(lid_cx - 34, lid_cy - 12, 28, 9, hx("#ffc4bb"), rot=rot)

    # Two faint frost sparkles, kept tiny so they never read as symbols.
    for sx, sy, sr in [(150, 170, 7), (906, 700, 7)]:
        c.thick_line((sx - sr, sy), (sx + sr, sy), 3, hx("#cfeef5"), alpha=0.4)
        c.thick_line((sx, sy - sr), (sx, sy + sr), 3, hx("#cfeef5"), alpha=0.4)

    return c


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "/output/entry.png"
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    write_png(out, downscale(draw()))


if __name__ == "__main__":
    main()
