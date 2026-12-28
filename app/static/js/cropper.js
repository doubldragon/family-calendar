// "Position the picture": move and zoom a photo inside a circle before it's uploaded.
// Cropper.open(file) gives a square JPEG (a Blob), or null if cancelled. It throws if the
// browser can't read the photo. Used by the chores page and the admin's Edit member page.
(function () {
  const MAX_ZOOM = 4;
  const SIDE = 512;          // of the canvas on screen, which is also what's saved
  const MAX_PHOTO = 2048;    // bigger photos are shrunk first, so dragging stays smooth

  // ----- Geometry -----
  // photo: {w, h}. view: {x, y, zoom}, where x, y is the photo's point at the circle's center.
  // At zoom 1 the photo just fills the circle.
  const clamp = (n, low, high) => Math.min(high, Math.max(low, n));
  const sideAt = (photo, zoom) => Math.min(photo.w, photo.h) / zoom;
  const startView = (photo) => ({ x: photo.w / 2, y: photo.h / 2, zoom: 1 });

  // The nearest view that keeps the circle filled.
  function clampView(photo, view) {
    const zoom = clamp(view.zoom, 1, MAX_ZOOM), half = sideAt(photo, zoom) / 2;
    return { x: clamp(view.x, half, photo.w - half), y: clamp(view.y, half, photo.h - half), zoom };
  }

  // Drag the photo by dx, dy (as a share of the circle's width).
  function moveBy(photo, view, dx, dy) {
    const side = sideAt(photo, view.zoom);
    return clampView(photo, { ...view, x: view.x - dx * side, y: view.y - dy * side });
  }

  // Zoom while the photo stays put at px, py (0 to 1 across the circle's square).
  function zoomAt(photo, view, zoom, px = 0.5, py = 0.5) {
    zoom = clamp(zoom, 1, MAX_ZOOM);
    const change = sideAt(photo, view.zoom) - sideAt(photo, zoom);
    return clampView(photo, { x: view.x + (px - 0.5) * change, y: view.y + (py - 0.5) * change, zoom });
  }

  // The square of the photo that's shown and saved.
  function cropRect(photo, view) {
    const side = sideAt(photo, view.zoom);
    return { x: view.x - side / 2, y: view.y - side / 2, side };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { startView, clampView, moveBy, zoomAt, cropRect };
    return;
  }

  // ----- The window -----
  let dialog = null, canvas, slider, source, photo, view, finish;
  const pointers = new Map();   // fingers (or the mouse) on the photo: id -> [x, y], 0 to 1

  function draw() {
    const crop = cropRect(photo, view), ctx = canvas.getContext("2d");
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(source, crop.x, crop.y, crop.side, crop.side, 0, 0, SIDE, SIDE);
    slider.value = view.zoom;
  }

  function show(next) { view = next; draw(); }

  function position(e) {
    const box = canvas.getBoundingClientRect();
    return [(e.clientX - box.left) / box.width, (e.clientY - box.top) / box.height];
  }

  // Middle of the fingers, and how far apart they are (0 for one).
  function grip() {
    const [a, b = a] = [...pointers.values()];
    return { x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2, gap: Math.hypot(a[0] - b[0], a[1] - b[1]) };
  }

  function build() {
    dialog = document.createElement("dialog");
    dialog.className = "cropper";
    dialog.setAttribute("aria-labelledby", "cropper-title");
    dialog.innerHTML = `
      <h2 id="cropper-title">Position the picture</h2>
      <div class="cropper-stage" tabindex="0" role="group" aria-label="Photo. Drag it, or use the arrow keys, to move it.">
        <canvas width="${SIDE}" height="${SIDE}"></canvas>
      </div>
      <label>Zoom <input type="range" min="1" max="${MAX_ZOOM}" step="0.01"></label>
      <div class="cropper-buttons">
        <button type="button" class="cropper-cancel">Cancel</button>
        <button type="button" class="cropper-use">Use picture</button>
      </div>`;
    document.body.append(dialog);
    canvas = dialog.querySelector("canvas");
    slider = dialog.querySelector("input");
    const stage = dialog.querySelector(".cropper-stage");

    stage.addEventListener("pointerdown", (e) => {
      if (pointers.size === 2) return;
      stage.setPointerCapture(e.pointerId);
      pointers.set(e.pointerId, position(e));
    });
    stage.addEventListener("pointermove", (e) => {
      if (!pointers.has(e.pointerId)) return;
      const before = grip();
      pointers.set(e.pointerId, position(e));
      const now = grip();
      let next = moveBy(photo, view, now.x - before.x, now.y - before.y);
      if (before.gap && now.gap) next = zoomAt(photo, next, next.zoom * now.gap / before.gap, now.x, now.y);
      show(next);
    });
    for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
      stage.addEventListener(type, (e) => pointers.delete(e.pointerId));
    }
    stage.addEventListener("wheel", (e) => {
      e.preventDefault();
      const pixels = e.deltaY * (e.deltaMode === 1 ? 16 : 1);   // some mice count in lines
      show(zoomAt(photo, view, view.zoom * Math.exp(-pixels / 400), ...position(e)));
    }, { passive: false });
    stage.addEventListener("keydown", (e) => {
      const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      if (!step) return;
      e.preventDefault();
      show(moveBy(photo, view, step[0] * 0.03, step[1] * 0.03));
    });
    slider.addEventListener("input", () => show(zoomAt(photo, view, Number(slider.value))));

    dialog.querySelector(".cropper-cancel").addEventListener("click", () => dialog.close());
    dialog.querySelector(".cropper-use").addEventListener("click", () => {
      canvas.toBlob((blob) => { finish(blob); dialog.close(); }, "image/jpeg", 0.92);
    });
    dialog.addEventListener("close", () => { finish(null); source = null; });   // no effect after "Use picture"
  }

  // The photo on a canvas: upright (the browser sees to that), not too big, white where see-through.
  async function read(file) {
    const url = URL.createObjectURL(file);
    try {
      const img = new Image();
      img.src = url;
      await img.decode();
      const scale = Math.min(1, MAX_PHOTO / Math.max(img.naturalWidth, img.naturalHeight));
      const out = document.createElement("canvas");
      out.width = Math.max(1, Math.round(img.naturalWidth * scale));
      out.height = Math.max(1, Math.round(img.naturalHeight * scale));
      const ctx = out.getContext("2d");
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, out.width, out.height);
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(img, 0, 0, out.width, out.height);
      return out;
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  async function open(file) {
    const loaded = await read(file);
    if (!dialog) build();
    if (dialog.open) return null;
    source = loaded;
    photo = { w: source.width, h: source.height };
    pointers.clear();
    show(startView(photo));
    dialog.showModal();
    dialog.querySelector(".cropper-stage").focus();
    return new Promise((resolve) => { finish = resolve; });
  }

  window.Cropper = { open };
})();
