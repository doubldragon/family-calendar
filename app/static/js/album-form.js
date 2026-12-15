// Album form: Test button checks the link and fills in the album name if it's empty.
(function () {
  const form = document.querySelector(".album-form");
  if (!form) return;
  const testBtn = form.querySelector(".test-button");
  const result = form.querySelector(".test-result");
  const nameInput = form.querySelector(".name-input");

  testBtn.addEventListener("click", async () => {
    const url = form.querySelector(".url-input").value;
    result.hidden = false;
    result.className = "test-result";
    result.textContent = "Checking…";
    testBtn.disabled = true;
    try {
      const resp = await fetch(window.ALBUM_FORM.testUrl, { method: "POST", body: new URLSearchParams({ url }) });
      const data = await resp.json();
      if (!data.ok) {
        result.classList.add("bad");
        result.textContent = data.error;
        return;
      }
      result.classList.add("good");
      const service = data.provider === "icloud" ? "iCloud" : "Google Photos";
      let text = `✓ Works. ${service} album${data.title ? ` “${data.title}”` : ""} with ` +
        `${data.count} photo${data.count === 1 ? "" : "s"}`;
      if (data.skipped_videos) text += ` (${data.skipped_videos} video${data.skipped_videos === 1 ? "" : "s"} will be skipped)`;
      text += ".";
      if (data.capped) text += ` Only the newest ${data.max_photos} will be used.`;
      result.textContent = text;
      if (data.title && !nameInput.value.trim()) nameInput.value = data.title.slice(0, 40);
    } catch (err) {
      result.classList.add("bad");
      result.textContent = "Couldn't run the test. Is the app still running?";
    } finally {
      testBtn.disabled = false;
    }
  });
})();
