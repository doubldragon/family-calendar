import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import colors

# Reference pairs from Sharma, Wu & Dalal (2005), "The CIEDE2000 Color-Difference Formula".
SHARMA = [
    ((50.0, 2.6772, -79.7751), (50.0, 0.0, -82.7485), 2.0425),
    ((50.0, 3.1571, -77.2803), (50.0, 0.0, -82.7485), 2.8615),
    ((50.0, 0.0, 0.0), (50.0, -1.0, 2.0), 2.3669),
    ((50.0, 2.49, -0.001), (50.0, -2.49, 0.0009), 7.1792),
    ((50.0, 2.5, 0.0), (73.0, 25.0, -18.0), 27.1492),
    ((50.0, 2.5, 0.0), (61.0, -5.0, 29.0), 22.8977),
    ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644),
    ((22.7233, 20.0904, -46.694), (23.0331, 14.973, -42.5619), 2.0373),
    ((2.0776, 0.0795, -1.135), (0.9033, -0.0636, -0.5514), 0.9082),
]


@pytest.mark.parametrize("lab1, lab2, expected", SHARMA)
def test_ciede2000_reference_values(lab1, lab2, expected):
    assert colors.ciede2000(lab1, lab2) == pytest.approx(expected, abs=1e-4)
    assert colors.ciede2000(lab2, lab1) == pytest.approx(expected, abs=1e-4)


def test_hex_to_lab_known_values():
    assert colors.hex_to_lab("#ffffff") == pytest.approx((100, 0, 0), abs=0.01)
    assert colors.hex_to_lab("#000000") == pytest.approx((0, 0, 0), abs=0.01)
    assert colors.hex_to_lab("#ff0000") == pytest.approx((53.24, 80.09, 67.20), abs=0.05)


@pytest.mark.parametrize("a, b", [
    ("#ff0000", "#f00a0a"),  # near-identical reds
    ("#2563eb", "#2a6af0"),  # near-identical blues
    ("#3cb44b", "#35a845"),  # near-identical greens
])
def test_similar_colors_rejected(a, b):
    assert colors.closest_conflict(a, [("X", b)], 20) is not None


@pytest.mark.parametrize("a, b", [
    ("#ff0000", "#0000ff"),
    ("#e6194b", "#3cb44b"),
    ("#4363d8", "#f58231"),
    ("#ffe119", "#911eb4"),
])
def test_distinct_colors_allowed(a, b):
    assert colors.closest_conflict(a, [("X", b)], 20) is None


def test_closest_conflict_reports_nearest():
    others = [("Far", "#0000ff"), ("Near", "#f00505"), ("Mid", "#e01010")]
    name, _, _ = colors.closest_conflict("#ff0000", others, 20)
    assert name == "Near"


def test_palette_is_mutually_distinct():
    # Every suggestion must itself pass the default rule against the others.
    for i, a in enumerate(colors.PALETTE):
        for b in colors.PALETTE[i + 1:]:
            assert colors.color_distance(a, b) >= 20, (a, b)


def test_suggest_color_avoids_existing():
    existing = ["#e6194b"]
    suggestion = colors.suggest_color(existing)
    assert suggestion != "#e6194b"
    assert colors.closest_conflict(suggestion, [("X", e) for e in existing], 20) is None
    assert colors.suggest_color([]) == colors.PALETTE[0]


def test_normalize_hex():
    assert colors.normalize_hex(" #ABCDEF ") == "#abcdef"
    assert colors.normalize_hex("abcdef") is None
    assert colors.normalize_hex("#abc") is None
    assert colors.normalize_hex(None) is None


def test_text_color_for():
    assert colors.text_color_for("#ffffff") == "#000000"
    assert colors.text_color_for("#ffe119") == "#000000"  # yellow -> black text
    assert colors.text_color_for("#000075") == "#ffffff"  # navy -> white text
    assert colors.text_color_for("#800000") == "#ffffff"
    # Saturated mid-tones: WCAG 2's ratio narrowly picks black, but white reads far better.
    assert colors.text_color_for("#eb194b") == "#ffffff"   # rgb(235, 25, 75)
    assert colors.text_color_for("#808000") == "#ffffff"
    assert colors.text_color_for("#42d4f4") == "#000000"   # light cyan still gets black


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_js_matches_python():
    """static/js/colors.js must agree with colors.py."""
    js = Path(colors.__file__).parent / "static" / "js" / "colors.js"
    pairs = [(a, b) for a in colors.PALETTE[:6] for b in colors.PALETTE[6:12]]
    script = (
        f"global.window = global; require({json.dumps(str(js))});"
        f"const pairs = {json.dumps(pairs)};"
        "console.log(JSON.stringify(pairs.map(([a,b]) => FamColors.colorDistance(a,b))));"
    )
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    js_values = json.loads(out.stdout)
    for (a, b), js_value in zip(pairs, js_values):
        assert js_value == pytest.approx(colors.color_distance(a, b), abs=1e-6)
