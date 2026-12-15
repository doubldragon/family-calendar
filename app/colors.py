"""Color helpers: perceptual distance (CIEDE2000), text contrast, color suggestions.

static/js/colors.js mirrors hex_to_lab / ciede2000 for the live check in the browser.
Keep the two in sync.
"""

import math
import re

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# Candidate colors offered as suggestions for new members (bright, distinct, readable).
PALETTE = [
    "#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#ffe119",
    "#42d4f4", "#f032e6", "#469990", "#9a6324", "#800000", "#000075",
    "#fabed4", "#aaffc3", "#808000", "#ffd8b1",
]


def normalize_hex(value: str) -> str | None:
    value = (value or "").strip()
    return value.lower() if HEX_RE.match(value) else None


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _srgb_to_linear(c: float) -> float:
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_lab(hex_color: str) -> tuple[float, float, float]:
    """sRGB hex -> CIE L*a*b* (D65 white point)."""
    r, g, b = (_srgb_to_linear(c) for c in hex_to_rgb(hex_color))
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = (0.2126729 * r + 0.7151522 * g + 0.0721750 * b) / 1.00000
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116

    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def ciede2000(lab1, lab2) -> float:
    """CIEDE2000 color difference (Sharma, Wu & Dalal 2005)."""
    L1, a1, b1 = lab1
    L2, a2, b2 = lab2

    C1 = math.hypot(a1, b1)
    C2 = math.hypot(a2, b2)
    C_bar7 = ((C1 + C2) / 2) ** 7
    G = 0.5 * (1 - math.sqrt(C_bar7 / (C_bar7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = math.hypot(a1p, b1), math.hypot(a2p, b2)

    def hue(b, ap):
        if b == 0 and ap == 0:
            return 0.0
        return math.degrees(math.atan2(b, ap)) % 360

    h1p, h2p = hue(b1, a1p), hue(b2, a2p)

    dLp = L2 - L1
    dCp = C2p - C1p
    if C1p * C2p == 0:
        dhp = 0.0
    elif abs(h2p - h1p) <= 180:
        dhp = h2p - h1p
    elif h2p - h1p > 180:
        dhp = h2p - h1p - 360
    else:
        dhp = h2p - h1p + 360
    dHp = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dhp / 2))

    Lp_bar = (L1 + L2) / 2
    Cp_bar = (C1p + C2p) / 2
    if C1p * C2p == 0:
        hp_bar = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hp_bar = (h1p + h2p) / 2
    elif h1p + h2p < 360:
        hp_bar = (h1p + h2p + 360) / 2
    else:
        hp_bar = (h1p + h2p - 360) / 2

    T = (1
         - 0.17 * math.cos(math.radians(hp_bar - 30))
         + 0.24 * math.cos(math.radians(2 * hp_bar))
         + 0.32 * math.cos(math.radians(3 * hp_bar + 6))
         - 0.20 * math.cos(math.radians(4 * hp_bar - 63)))
    d_theta = 30 * math.exp(-(((hp_bar - 275) / 25) ** 2))
    Cp_bar7 = Cp_bar ** 7
    R_C = 2 * math.sqrt(Cp_bar7 / (Cp_bar7 + 25 ** 7))
    S_L = 1 + 0.015 * (Lp_bar - 50) ** 2 / math.sqrt(20 + (Lp_bar - 50) ** 2)
    S_C = 1 + 0.045 * Cp_bar
    S_H = 1 + 0.015 * Cp_bar * T
    R_T = -math.sin(math.radians(2 * d_theta)) * R_C

    return math.sqrt(
        (dLp / S_L) ** 2
        + (dCp / S_C) ** 2
        + (dHp / S_H) ** 2
        + R_T * (dCp / S_C) * (dHp / S_H)
    )


def color_distance(hex1: str, hex2: str) -> float:
    return ciede2000(hex_to_lab(hex1), hex_to_lab(hex2))


def closest_conflict(color: str, others: list[tuple[str, str]], min_distance: float):
    """Return (name, color, distance) of the closest member closer than min_distance, else None.

    `others` is a list of (name, hex color) pairs.
    """
    worst = None
    for name, other in others:
        d = color_distance(color, other)
        if d < min_distance and (worst is None or d < worst[2]):
            worst = (name, other, d)
    return worst


def suggest_color(existing: list[str]) -> str:
    """Palette color farthest from all existing colors."""
    if not existing:
        return PALETTE[0]
    return max(PALETTE, key=lambda c: min(color_distance(c, e) for e in existing))


def _relative_luminance(hex_color: str) -> float:
    r, g, b = (_srgb_to_linear(c) for c in hex_to_rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _apca_y(hex_color: str) -> float:
    """Screen luminance as APCA models it (simple 2.4 gamma, soft clamp near black)."""
    r, g, b = ((c / 255) ** 2.4 for c in hex_to_rgb(hex_color))
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    return y + (0.022 - y) ** 1.414 if y < 0.022 else y


def apca_contrast(text_hex: str, bg_hex: str) -> float:
    """APCA lightness contrast |Lc| (0 to about 106) of text on a background."""
    yt, yb = _apca_y(text_hex), _apca_y(bg_hex)
    if yb > yt:   # dark text on a light background
        lc = (yb ** 0.56 - yt ** 0.57) * 1.14
    else:         # light text on a dark background
        lc = (yb ** 0.65 - yt ** 0.62) * 1.14
    return max(0.0, abs(lc) - 0.027) * 100


def text_color_for(bg_hex: str) -> str:
    """'#000000' or '#ffffff', whichever reads better on bg_hex.

    Uses APCA (the contrast method planned for WCAG 3), not the WCAG 2 ratio: WCAG 2
    picks black on saturated mid-tones such as #eb194b, where white is far easier to read."""
    black = apca_contrast("#000000", bg_hex)
    white = apca_contrast("#ffffff", bg_hex)
    return "#000000" if black > white else "#ffffff"
