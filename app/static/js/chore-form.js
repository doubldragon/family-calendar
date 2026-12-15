// Chore form: show fields for the chosen kind, reorder people, keep "Next up" in sync.
(function () {
  const form = document.querySelector(".chore-form");
  if (!form) return;
  const picker = form.querySelector(".assignee-picker");
  const nextUp = form.querySelector(".next-up");

  function kind() {
    const checked = form.querySelector('input[name="kind"]:checked');
    return checked ? checked.value : form.querySelector('input[name="kind"]').value;
  }

  function showKind() {
    const rotating = kind() === "rotating";
    form.querySelectorAll(".rotating-only").forEach((el) => (el.hidden = !rotating));
    form.querySelectorAll(".dated-only").forEach((el) => (el.hidden = rotating));
    // Hidden fields shouldn't block submit or be sent.
    form.querySelectorAll(".dated-only input").forEach((el) => (el.disabled = rotating));
    nextUp.disabled = !rotating;
  }

  function syncNextUp() {
    const current = nextUp.value || nextUp.dataset.selected;
    nextUp.innerHTML = "";
    picker.querySelectorAll('input[name="assignees"]:checked').forEach((box) => {
      const opt = new Option(box.dataset.name, box.value);
      if (box.value === current) opt.selected = true;
      nextUp.add(opt);
    });
    if (!nextUp.options.length) nextUp.add(new Option("Pick people above", ""));
  }

  function updateMoveButtons() {
    const items = [...picker.children];
    items.forEach((li, i) => {
      li.querySelector('[data-move="up"]').disabled = i === 0;
      li.querySelector('[data-move="down"]').disabled = i === items.length - 1;
    });
  }

  picker.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-move]");
    if (!btn) return;
    const li = btn.closest("li");
    if (btn.dataset.move === "up" && li.previousElementSibling) {
      picker.insertBefore(li, li.previousElementSibling);
    } else if (btn.dataset.move === "down" && li.nextElementSibling) {
      picker.insertBefore(li.nextElementSibling, li);
    }
    updateMoveButtons();
    syncNextUp();
  });

  picker.addEventListener("change", syncNextUp);
  form.querySelectorAll('input[name="kind"]').forEach((r) => r.addEventListener("change", showKind));

  const addDate = form.querySelector(".add-date");
  if (addDate) {
    addDate.addEventListener("click", () => {
      const list = form.querySelector(".date-list");
      const input = document.createElement("input");
      input.type = "date";
      input.name = "dates";
      list.append(input);
      input.focus();
    });
  }

  showKind();
  updateMoveButtons();
  syncNextUp();
})();
