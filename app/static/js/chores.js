// Phone page: sign in once per phone with a member's PIN (or the admin's), then show that
// person's chores and save each checkbox as it's tapped. The phone remembers a token from the
// server, never the PIN.
(function () {
  const TOKEN_KEY = "member-token";   // shared by every page members sign in to
  const $ = (id) => document.getElementById(id);
  const urls = document.body.dataset;
  const screens = ["view", "picker", "pin-form", "offline"];

  function show(id) {
    for (const s of screens) $(s).hidden = s !== id;
  }

  function api(url, options = {}) {
    const headers = { Authorization: `Bearer ${localStorage.getItem(TOKEN_KEY)}` };
    if (options.body) headers["Content-Type"] = "application/json";
    return fetch(url + location.search, { cache: "no-store", ...options, headers });
  }

  function signOut() {
    localStorage.removeItem(TOKEN_KEY);
    $("view").innerHTML = "";
    location.reload();   // a fresh list: names, colors, and who has a PIN
  }

  // ----- Chores -----
  // The signed-in HTML, or null if it can't be loaded (after signing out if the token is no good).
  async function fetchView() {
    const resp = await api(urls.viewUrl);
    if (resp.status === 401) { signOut(); return null; }
    if (!resp.ok) throw new Error(resp.status);
    return resp.text();
  }

  async function load() {
    if (!localStorage.getItem(TOKEN_KEY)) { show("picker"); return; }
    try {
      const html = await fetchView();
      if (html === null) return;
      $("view").innerHTML = html;
      show("view");
    } catch (err) {
      show("offline");
    }
  }

  // Checking a chore can change the streak. Only the stats are replaced, so the
  // checkboxes don't move while someone is tapping them.
  async function refreshStats() {
    try {
      const html = await fetchView();
      if (html === null) return;
      const fresh = new DOMParser().parseFromString(html, "text/html").getElementById("stats");
      $("stats").replaceWith(fresh);
    } catch (err) { /* they'll be right next time */ }
  }

  $("view").addEventListener("change", async (e) => {
    const box = e.target;
    if (!box.matches("input[data-member]")) return;
    const main = box.closest("main"), error = main.querySelector(".error");
    error.hidden = true;
    box.disabled = true;
    try {
      const resp = await api(box.dataset.url, {
        method: "PUT",
        body: JSON.stringify({ member_id: Number(box.dataset.member), date: main.dataset.date, done: box.checked }),
      });
      if (resp.status === 401) { signOut(); return; }
      if (resp.status === 409) { load(); return; }           // a new day, or the chore was edited
      if (!resp.ok) throw new Error(resp.status);
      refreshStats();
    } catch (err) {
      box.checked = !box.checked;
      error.textContent = "Couldn't save. Check that you're on the home Wi-Fi and try again.";
      error.hidden = false;
    }
    box.disabled = false;
  });

  $("view").addEventListener("click", (e) => { if (e.target.id === "switch") signOut(); });
  $("retry").addEventListener("click", load);

  // ----- Signing in -----
  const form = $("pin-form"), pinError = $("pin-error");
  let who = null, creating = false;

  function setMode(create) {
    creating = create;
    $("pin-title").textContent = create ? "Create a PIN" : "Enter your PIN";
    $("pin-help").hidden = $("confirm").hidden = !create;
    form.confirm.required = create;
    form.querySelector(".submit").textContent = create ? "Save PIN" : "Sign in";
    form.reset();
  }

  function fail(message) {
    pinError.textContent = message;
    pinError.hidden = false;
    form.reset();
    form.pin.focus();
  }

  $("picker").addEventListener("click", (e) => {
    const button = e.target.closest(".person");
    if (!button) return;
    who = button.dataset.who === "admin" ? "admin" : Number(button.dataset.who);
    const bar = form.querySelector(".who-bar");
    bar.style.background = button.style.background;
    bar.style.color = button.style.color;
    bar.querySelector(".who-name").textContent = button.dataset.name;
    pinError.hidden = true;
    setMode(button.dataset.hasPin === "false");
    show("pin-form");
    form.pin.focus();
  });

  $("back").addEventListener("click", () => show("picker"));

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    pinError.hidden = true;
    const pin = form.pin.value;
    if (creating && pin !== form.confirm.value) { fail("The PINs don't match."); return; }
    const button = form.querySelector(".submit");
    button.disabled = true;
    try {
      const resp = await api(urls.signInUrl, { method: "POST", body: JSON.stringify({ who, pin, create: creating }) });
      const body = await resp.json().catch(() => ({}));
      if (resp.ok) {
        localStorage.setItem(TOKEN_KEY, body.token);
        form.reset();
        await load();
      } else if (resp.status === 404) {
        location.reload();                                   // that member was deleted
      } else {
        if (resp.status === 409) setMode(!body.has_pin);     // the PIN was set or removed meanwhile
        fail(body.error || "Something went wrong. Try again.");
      }
    } catch (err) {
      fail("Couldn't sign in. Check that you're on the home Wi-Fi and try again.");
    }
    button.disabled = false;
  });

  // Coming back to the page later: show the current day and what others have checked off.
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && localStorage.getItem(TOKEN_KEY)) load();
  });

  load();
})();
