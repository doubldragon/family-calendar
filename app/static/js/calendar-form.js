// Calendar form: show the color picker for shared calendars, live color check, Test button.
(function () {
  const form = document.querySelector(".calendar-form");
  if (!form) return;
  const cfg = window.CALENDAR_FORM;
  const sharedOnly = form.querySelector(".shared-only");
  const colorInput = form.querySelector(".color-input");
  const sharedSwatch = form.querySelector(".shared-swatch");

  function showShared() {
    const owner = form.querySelector('input[name="owner"]:checked');
    const shared = owner && owner.value === "shared";
    sharedOnly.hidden = !shared;
    colorInput.disabled = !shared;
  }
  form.querySelectorAll('input[name="owner"]').forEach((r) => r.addEventListener("change", showShared));
  colorInput.addEventListener("input", () => (sharedSwatch.style.background = colorInput.value));
  FamColors.attachColorCheck(colorInput, form.querySelector(".color-warning"), cfg.others, cfg.minDistance);
  showShared();

  // --- Test button ---
  const testBtn = form.querySelector(".test-button");
  const result = form.querySelector(".test-result");

  function formatStart(e) {
    const [d, t] = e.start.split("T");
    const date = new Date(d + "T00:00");
    const day = date.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
    if (e.all_day || !t) return day;
    const [h, m] = t.split(":").map(Number);
    const time = new Date(2000, 0, 1, h, m).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
    return `${day}, ${time}`;
  }

  testBtn.addEventListener("click", async () => {
    const url = form.querySelector(".url-input").value;
    result.hidden = false;
    result.className = "test-result";
    result.textContent = "Checking…";
    testBtn.disabled = true;
    try {
      const resp = await fetch(cfg.testUrl, { method: "POST", body: new URLSearchParams({ url }) });
      const data = await resp.json();
      result.innerHTML = "";
      if (!data.ok) {
        result.classList.add("bad");
        result.textContent = data.error;
        return;
      }
      result.classList.add("good");
      const head = document.createElement("p");
      head.textContent = `✓ Works. ${data.count} event${data.count === 1 ? "" : "s"} in the next few months.`;
      result.append(head);
      if (data.upcoming.length) {
        const ul = document.createElement("ul");
        for (const e of data.upcoming) {
          const li = document.createElement("li");
          li.textContent = `${formatStart(e)} · ${e.summary}`;
          ul.append(li);
        }
        result.append(ul);
      }
    } catch (err) {
      result.classList.add("bad");
      result.textContent = "Couldn't run the test. Is the app still running?";
    } finally {
      testBtn.disabled = false;
    }
  });
})();
