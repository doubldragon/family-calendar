// Phone page: save each checkbox as it's tapped.
(function () {
  const error = document.getElementById("error");

  document.addEventListener("change", async (e) => {
    const box = e.target;
    if (!box.matches("input[data-member]")) return;
    error.hidden = true;
    box.disabled = true;
    try {
      const resp = await fetch(box.dataset.url + location.search, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ member_id: Number(box.dataset.member), date: document.body.dataset.date,
                               done: box.checked }),
      });
      if (resp.status === 409) { location.reload(); return; } // a new day, or the chore was edited
      if (!resp.ok) throw new Error(resp.status);
    } catch (err) {
      box.checked = !box.checked;
      error.textContent = "Couldn't save. Check that you're on the home Wi-Fi and try again.";
      error.hidden = false;
    }
    box.disabled = false;
  });

  // Coming back to the page later: show the current day and what others have checked off.
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") location.reload();
  });
})();
