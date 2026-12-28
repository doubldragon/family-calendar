"""Positioning a picture before it's uploaded: the geometry in cropper.js (run under Node), and where it's loaded."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import models

CROPPER_JS = Path(__file__).parent.parent / "app" / "static" / "js" / "cropper.js"
PHOTOS = [(1200, 800), (800, 1200), (500, 500), (3000, 200)]
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def run_js(body: str):
    script = f"const C = require({json.dumps(str(CROPPER_JS))}); console.log(JSON.stringify((() => {{ {body} }})()));"
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


@needs_node
def test_starts_with_the_middle_square():
    got = run_js(f"return {json.dumps(PHOTOS)}.map(([w, h]) => C.cropRect({{w, h}}, C.startView({{w, h}})));")
    assert got == [{"x": 200, "y": 0, "side": 800}, {"x": 0, "y": 200, "side": 800},
                   {"x": 0, "y": 0, "side": 500}, {"x": 1400, "y": 0, "side": 200}]


@needs_node
def test_dragging_follows_the_finger_and_stops_at_the_edges():
    got = run_js("""
        const p = {w: 1200, h: 800}, v = C.zoomAt(p, C.startView(p), 2);
        return [[0.25, -0.1], [9, 9], [-9, -9]].map(([dx, dy]) => C.cropRect(p, C.moveBy(p, v, dx, dy)));""")
    # Zoomed in twice, the square is 400 wide and starts at 400, 200.
    assert got == [{"x": 300, "y": 240, "side": 400}, {"x": 0, "y": 0, "side": 400},
                   {"x": 800, "y": 400, "side": 400}]


@needs_node
def test_zooming_keeps_the_point_under_the_fingers():
    before, after = run_js("""
        const p = {w: 1200, h: 800}, px = 0.7, py = 0.4;
        const at = (v) => { const c = C.cropRect(p, v); return [c.x + px * c.side, c.y + py * c.side]; };
        const v = C.zoomAt(p, C.startView(p), 1.5);
        return [at(v), at(C.zoomAt(p, v, 3, px, py))];""")
    assert after == pytest.approx(before)


@needs_node
def test_zoom_limits():
    assert run_js("""
        const p = {w: 1200, h: 800};
        return [0.1, 2, 50].map((z) => C.zoomAt(p, C.startView(p), z).zoom);""") == [1, 2, 4]


@needs_node
def test_the_circle_is_always_filled():
    crops = run_js(f"""
        const out = [];
        for (const [w, h] of {json.dumps(PHOTOS)}) {{
          let v = C.startView({{w, h}});
          for (let i = 0; i < 300; i++) {{          // the same wild moves every time
            const n = (k) => Math.sin(i * k) * 0.8;
            v = i % 2 ? C.moveBy({{w, h}}, v, n(1.3), n(2.1)) : C.zoomAt({{w, h}}, v, v.zoom * (1 + n(0.7)), 0.5 + n(3) / 2, 0.5 + n(5) / 2);
            const c = C.cropRect({{w, h}}, v);
            out.push([c.x, c.y, w - c.x - c.side, h - c.y - c.side, c.side]);
          }}
        }}
        return out;""")
    assert len(crops) == 1200
    assert min(min(c[:4]) for c in crops) > -1e-6 and min(c[4] for c in crops) >= 50


def test_both_pages_load_it(app, authed_client):
    with app.test_request_context():
        alex = models.create_member("Alex", "#e6194b")
    for url in ("/chores", f"/admin/members/{alex}/edit"):
        html = authed_client.get(url).text
        assert "js/cropper.js" in html and "css/cropper.css" in html
