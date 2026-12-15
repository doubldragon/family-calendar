// Theme page: picking a theme fills in its colors; color changes update the card's preview live.
(function () {
  for (const card of document.querySelectorAll(".theme-card")) {
    const select = card.querySelector(".preset-select");
    const inputs = card.querySelectorAll('input[type="color"]');
    const show = (input) => card.style.setProperty(input.dataset.var, input.value);
    inputs.forEach((input) => input.addEventListener("input", () => show(input)));
    select.addEventListener("change", () => {
      const p = window.THEME_PRESETS[select.value];
      for (const input of inputs) {
        input.value = p[input.name];
        show(input);
      }
      card.querySelector(".theme-label").textContent = p.label;
    });
  }
})();
