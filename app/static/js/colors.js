// Mirrors app/colors.py (hex_to_lab, ciede2000). Keep the two in sync.
(function (global) {
  function srgbToLinear(c) {
    c /= 255;
    return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  }

  function hexToLab(hex) {
    const h = hex.replace("#", "");
    const r = srgbToLinear(parseInt(h.slice(0, 2), 16));
    const g = srgbToLinear(parseInt(h.slice(2, 4), 16));
    const b = srgbToLinear(parseInt(h.slice(4, 6), 16));
    const x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047;
    const y = (0.2126729 * r + 0.7151522 * g + 0.072175 * b) / 1.0;
    const z = (0.0193339 * r + 0.119192 * g + 0.9503041 * b) / 1.08883;
    const f = (t) => (t > 216 / 24389 ? Math.cbrt(t) : ((24389 / 27) * t + 16) / 116);
    const fx = f(x), fy = f(y), fz = f(z);
    return [116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)];
  }

  const rad = (d) => (d * Math.PI) / 180;
  const deg = (r) => (r * 180) / Math.PI;

  function ciede2000(lab1, lab2) {
    const [L1, a1, b1] = lab1, [L2, a2, b2] = lab2;
    const C1 = Math.hypot(a1, b1), C2 = Math.hypot(a2, b2);
    const Cb7 = Math.pow((C1 + C2) / 2, 7);
    const G = 0.5 * (1 - Math.sqrt(Cb7 / (Cb7 + Math.pow(25, 7))));
    const a1p = (1 + G) * a1, a2p = (1 + G) * a2;
    const C1p = Math.hypot(a1p, b1), C2p = Math.hypot(a2p, b2);
    const hue = (b, ap) => (b === 0 && ap === 0 ? 0 : (deg(Math.atan2(b, ap)) + 360) % 360);
    const h1p = hue(b1, a1p), h2p = hue(b2, a2p);

    const dLp = L2 - L1, dCp = C2p - C1p;
    let dhp;
    if (C1p * C2p === 0) dhp = 0;
    else if (Math.abs(h2p - h1p) <= 180) dhp = h2p - h1p;
    else if (h2p - h1p > 180) dhp = h2p - h1p - 360;
    else dhp = h2p - h1p + 360;
    const dHp = 2 * Math.sqrt(C1p * C2p) * Math.sin(rad(dhp / 2));

    const Lpb = (L1 + L2) / 2, Cpb = (C1p + C2p) / 2;
    let hpb;
    if (C1p * C2p === 0) hpb = h1p + h2p;
    else if (Math.abs(h1p - h2p) <= 180) hpb = (h1p + h2p) / 2;
    else if (h1p + h2p < 360) hpb = (h1p + h2p + 360) / 2;
    else hpb = (h1p + h2p - 360) / 2;

    const T = 1 - 0.17 * Math.cos(rad(hpb - 30)) + 0.24 * Math.cos(rad(2 * hpb))
      + 0.32 * Math.cos(rad(3 * hpb + 6)) - 0.2 * Math.cos(rad(4 * hpb - 63));
    const dTheta = 30 * Math.exp(-Math.pow((hpb - 275) / 25, 2));
    const Cpb7 = Math.pow(Cpb, 7);
    const RC = 2 * Math.sqrt(Cpb7 / (Cpb7 + Math.pow(25, 7)));
    const SL = 1 + (0.015 * Math.pow(Lpb - 50, 2)) / Math.sqrt(20 + Math.pow(Lpb - 50, 2));
    const SC = 1 + 0.045 * Cpb, SH = 1 + 0.015 * Cpb * T;
    const RT = -Math.sin(rad(2 * dTheta)) * RC;
    return Math.sqrt(Math.pow(dLp / SL, 2) + Math.pow(dCp / SC, 2) + Math.pow(dHp / SH, 2)
      + RT * (dCp / SC) * (dHp / SH));
  }

  function colorDistance(hex1, hex2) {
    return ciede2000(hexToLab(hex1), hexToLab(hex2));
  }

  // Wire up a color input: show a live warning when it's too close to another member.
  // others: [{name, color}], minDistance: number
  function attachColorCheck(input, warningEl, others, minDistance) {
    function check() {
      let worst = null;
      for (const o of others) {
        const d = colorDistance(input.value, o.color);
        if (d < minDistance && (!worst || d < worst.d)) worst = { ...o, d };
      }
      if (worst) {
        warningEl.innerHTML = "";
        const sw = document.createElement("span");
        sw.className = "swatch small";
        sw.style.background = worst.color;
        warningEl.append("Too close to ", sw, ` ${worst.name}. Pick a more different color.`);
        warningEl.hidden = false;
      } else {
        warningEl.hidden = true;
      }
    }
    input.addEventListener("input", check);
    check();
  }

  global.FamColors = { hexToLab, ciede2000, colorDistance, attachColorCheck };
})(window);
