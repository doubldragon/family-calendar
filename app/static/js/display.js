// Wall display: month calendar with continuous multi-day bars, and today's chores.
//
// Layout rules
//   - All-day events, and timed events lasting 24h+ across days, are BARS that stretch
//     across days. Bars crossing a week boundary continue on the next row (flat edge + arrow).
//   - Other timed events are ITEMS on their start day (a 10pm-1am event stays on its first day).
//   - Each week row has `capacity` lines. Bars get lanes (stacked so they never overlap);
//     the last line is reserved so a day can always show "+N more".
//   - A day's items start below the lowest bar lane used in that day's column.
//
// The pure functions (classify, layoutWeek, fmtTime, ...) are exported for tests under Node.

(function (root) {
  "use strict";

  // ---------- Pure helpers (dates as ISO strings; UTC day numbers avoid DST issues) ----------
  const DAY_MS = 86400000;

  function toDays(iso) {
    const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
    return Date.UTC(y, m - 1, d) / DAY_MS;
  }

  function fromDays(n) {
    return new Date(n * DAY_MS).toISOString().slice(0, 10);
  }

  function minutesOf(iso) {
    if (iso.length <= 10) return 0;
    const [h, m] = iso.slice(11, 16).split(":").map(Number);
    return h * 60 + m;
  }

  // 9:00 -> "9a", 16:30 -> "4:30p"
  function fmtTime(minutes) {
    const h = Math.floor(minutes / 60), m = minutes % 60;
    const h12 = ((h + 11) % 12) + 1;
    return `${h12}${m ? ":" + String(m).padStart(2, "0") : ""}${h < 12 ? "a" : "p"}`;
  }

  function byText(a, b) {
    return a.summary < b.summary ? -1 : a.summary > b.summary ? 1 : 0;
  }

  // events: [{start, end, all_day, summary, color, text, who}] -> {bars, items}
  // bars:  {...event, startDay, endDay (exclusive), timed}
  // items: {...event, day, minute}
  function classify(events) {
    const bars = [], items = [];
    for (const e of events) {
      const startDay = toDays(e.start);
      const endIso = e.end || e.start;
      if (e.all_day) {
        const endDay = Math.max(toDays(endIso), startDay + 1);
        bars.push({ ...e, startDay, endDay, timed: false });
        continue;
      }
      const durationMin = (toDays(endIso) - startDay) * 1440 + minutesOf(endIso) - minutesOf(e.start);
      // Last day the event touches (ending exactly at midnight doesn't count that day).
      let lastDay = toDays(endIso);
      if (minutesOf(endIso) === 0 && lastDay > startDay) lastDay -= 1;
      if (lastDay > startDay && durationMin >= 1440) {
        bars.push({ ...e, startDay, endDay: lastDay + 1, timed: true });
      } else {
        items.push({ ...e, day: startDay, minute: minutesOf(e.start) });
      }
    }
    return { bars, items };
  }

  // Lay out one week (weekStart = day number of its Sunday).
  // Returns {bars: [{ev, col, span, row, contLeft, contRight}], items: [{ev, col, row}],
  //          more: [{col, row, count}]}. Rows are 0-based within the event area.
  function layoutWeek(weekStart, bars, items, capacity) {
    capacity = Math.max(2, capacity);
    const weekEnd = weekStart + 7;
    const segs = bars
      .filter((b) => b.startDay < weekEnd && b.endDay > weekStart)
      .map((b) => {
        const from = Math.max(b.startDay, weekStart), to = Math.min(b.endDay, weekEnd);
        return { ev: b, col: from - weekStart, span: to - from,
                 contLeft: b.startDay < weekStart, contRight: b.endDay > weekEnd };
      })
      .sort((a, b) => a.col - b.col || b.span - a.span || byText(a.ev, b.ev));

    const laneEnds = [];
    for (const s of segs) {
      let lane = laneEnds.findIndex((end) => end <= s.col);
      if (lane === -1) lane = laneEnds.length;
      laneEnds[lane] = s.col + s.span;
      s.row = lane;
    }

    const maxBarRow = capacity - 2; // keep the last line free for "+N more"
    const shownBars = segs.filter((s) => s.row <= maxBarRow);
    const hiddenBars = segs.filter((s) => s.row > maxBarRow);
    const covers = (s, col) => col >= s.col && col < s.col + s.span;

    const outItems = [], more = [];
    for (let col = 0; col < 7; col++) {
      const day = weekStart + col;
      const top = shownBars.filter((s) => covers(s, col)).reduce((m, s) => Math.max(m, s.row + 1), 0);
      const dayItems = items.filter((i) => i.day === day)
        .sort((a, b) => a.minute - b.minute || byText(a, b));
      const hidden = hiddenBars.filter((s) => covers(s, col)).length;
      const available = capacity - top;

      // Items take 1 line, or 2 when their title is long (ev.lines, set by the renderer).
      const needed = dayItems.reduce((n, ev) => n + (ev.lines || 1), 0);
      let row = top, placed = 0;
      if (hidden === 0 && needed <= available) {
        for (const ev of dayItems) { outItems.push({ ev, col, row, lines: ev.lines || 1 }); row += ev.lines || 1; }
      } else {
        const limit = capacity - 1; // last line is for "+N more"
        for (const ev of dayItems) {
          const lines = ev.lines || 1;
          if (row + lines > limit) break;
          outItems.push({ ev, col, row, lines });
          row += lines;
          placed++;
        }
        more.push({ col, row, count: dayItems.length - placed + hidden });
      }
    }
    return { bars: shownBars, items: outItems, more };
  }

  // Day for the QR code: the last one with no events. If every day has some, the one with
  // the fewest (the latest, when tied). bars and items come from classify().
  function qrDay(gridStart, gridEnd, bars, items) {
    let best = gridEnd - 1, fewest = Infinity;
    for (let day = gridEnd - 1; day >= gridStart && fewest > 0; day--) {
      const count = bars.filter((b) => b.startDay <= day && day < b.endDay).length
        + items.filter((i) => i.day === day).length;
      if (count < fewest) { best = day; fewest = count; }
    }
    return best;
  }

  const MONTHS = ["January", "February", "March", "April", "May", "June", "July",
                  "August", "September", "October", "November", "December"];

  // ["A"] -> "A", ["A", "B"] -> "A & B", ["A", "B", "C"] -> "A, B & C"
  function joinNames(names) {
    return names.length < 3 ? names.join(" & ") : `${names.slice(0, -1).join(", ")} & ${names.at(-1)}`;
  }

  // Chore stats: how far along its track a streak is (0 to 1), and how long the stats stay
  // up between photos (one photo's turn, but 2 to 5 minutes).
  const FULL_STREAK = 30;
  function streakAt(days) { return Math.min(days, FULL_STREAK) / FULL_STREAK; }
  function statsHoldSeconds(photoSeconds) { return Math.min(300, Math.max(120, photoSeconds)); }

  const api = { toDays, fromDays, minutesOf, fmtTime, classify, layoutWeek, qrDay, joinNames, streakAt, statsHoldSeconds };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
    return;
  }

  // ---------- Browser ----------
  const cfg = root.DISPLAY;
  const CHORE_POLL_SECONDS = 10;
  // Sizes in % of screen height. JS sets these as CSS variables so measuring and CSS agree.
  const GAP = 1;         // px between event lines (matches .week row-gap)
  const MARGIN = 2;      // px: .ev left + right margin

  // Sizing factors live in display.css (--k-*), so they can be tuned in one place.
  function cssFactor(name, fallback) {
    const v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name));
    return Number.isFinite(v) ? v : fallback;
  }
  let LINE, EV_FONT, EV_PAD, TIME_GAP, DAYNUM;
  function readSizes() {
    LINE = cssFactor("--k-line", 1.8);
    EV_FONT = cssFactor("--k-ev-font", 1.4);
    EV_PAD = cssFactor("--k-ev-pad", 0.15);
    TIME_GAP = cssFactor("--k-time-gap", 0.45);
    DAYNUM = cssFactor("--k-daynum", 2.6);
  }

  const $ = (id) => document.getElementById(id);
  const screen = $("screen");
  const params = new URLSearchParams(location.search);
  const overrides = cfg.dev && (params.has("date") || params.has("time"));

  let data = null, version = null, offsetMs = 0, loading = false, firstLoad = true;
  let unit = 0; // px per 1% of screen height

  function pad(n) { return String(n).padStart(2, "0"); }
  function localIso(d) { return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; }
  function simNow() { return new Date(Date.now() + offsetMs); }

  // ----- Sizing (incl. dev ?frame=1920x1080) -----
  function applySize() {
    const frame = cfg.dev && /^(\d+)x(\d+)$/.exec(params.get("frame") || "");
    let w = innerWidth, h = innerHeight;
    if (frame) {
      w = +frame[1]; h = +frame[2];
      const scale = Math.min(innerWidth / w, innerHeight / h);
      Object.assign(screen.style, { width: w + "px", height: h + "px",
        transform: `scale(${scale})`, transformOrigin: "top left",
        position: "absolute", left: (innerWidth - w * scale) / 2 + "px", top: (innerHeight - h * scale) / 2 + "px" });
      document.body.classList.add("framed");
    }
    unit = h / 100;
    const rs = document.documentElement.style;
    rs.setProperty("--u", unit + "px");
    readSizes();
  }

  // ----- Rendering -----
  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function renderClock() {
    const n = simNow();
    $("time").textContent = n.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
    // On someone's birthday the date gives way to a greeting.
    const names = data.birthdays_today || [];
    const head = $("today");
    head.classList.toggle("birthday", names.length > 0);
    head.textContent = names.length
      ? `Happy Birthday, ${joinNames(names)}!!!`
      : n.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
  }

  // One <img> kept across redraws so it doesn't blink. Reloaded only if the address changes.
  const qr = el("img", "qr");
  qr.alt = "QR code for the chores page";
  function qrImage(weekHeight) {
    const src = `${cfg.qrUrl}?for=${encodeURIComponent(data.chores_url)}`;
    if (qr.getAttribute("src") !== src) qr.src = src;
    qr.style.width = qr.style.height = `${Math.floor(Math.min(unit * 8, weekHeight - unit * (DAYNUM + 1)))}px`;
    return qr;
  }

  function renderCalendar() {
    const todayDays = toDays(data.today);
    const todayMonth = Number(data.today.split("-")[1]);
    const start = toDays(data.grid_start), end = toDays(data.grid_end);
    const weeksCount = (end - start) / 7;
    const weeks = $("weeks");
    weeks.innerHTML = "";
    weeks.style.gridTemplateRows = `repeat(${weeksCount}, 1fr)`;

    const weekHeight = weeks.clientHeight / weeksCount;
    const capacity = Math.floor((weekHeight - unit * DAYNUM - GAP) / (unit * LINE + GAP));
    const { bars, items } = classify(data.events);
    const birthdaysOn = new Map();
    for (const b of data.birthdays || []) {
      if (!birthdaysOn.has(b.date)) birthdaysOn.set(b.date, []);
      birthdaysOn.get(b.date).push(b);
    }
    // Long titles get two lines: measure each "4:30p Title" against the column width.
    const colWidth = weeks.clientWidth / 7;
    // Timed events have two left-aligned columns: time | title. Each day's time column is
    // as wide as the widest time on that day, so titles line up without a big gap.
    const ctx = (renderCalendar.canvas ||= document.createElement("canvas")).getContext("2d");
    const family = getComputedStyle(document.body).fontFamily;
    const timeGap = unit * TIME_GAP;
    ctx.font = `800 ${unit * EV_FONT}px ${family}`;
    const dayTimeWidth = new Map();
    for (const it of items) {
      const w = Math.ceil(ctx.measureText(fmtTime(it.minute)).width) + 1;
      dayTimeWidth.set(it.day, Math.max(dayTimeWidth.get(it.day) || 0, w));
    }
    ctx.font = `600 ${unit * EV_FONT}px ${family}`;
    for (const it of items) {
      it.timeWidth = dayTimeWidth.get(it.day);
      const titleRoom = colWidth - MARGIN - unit * EV_PAD * 2 - it.timeWidth - timeGap;
      it.lines = ctx.measureText(it.summary).width > titleRoom ? 2 : 1;
    }

    const qrOn = data.chores_url ? qrDay(start, end, bars, items) : null;
    for (let w = 0; w < weeksCount; w++) {
      const ws = start + w * 7;
      const week = el("div", "week");
      week.style.gridTemplateRows = `var(--daynum) repeat(${Math.max(2, capacity)}, var(--line)) 1fr`;

      for (let c = 0; c < 7; c++) {
        const dayNum = ws + c;
        const iso = fromDays(dayNum);
        const [, m, d] = iso.split("-").map(Number);
        const cell = el("div", "day");
        cell.style.gridColumn = String(c + 1);
        // Shade months other than the current one (the grid shows at most 3 months).
        if (m !== todayMonth) cell.classList.add("alt-month");
        if (dayNum < todayDays) cell.classList.add("past");
        if (dayNum === todayDays) cell.classList.add("today");
        const label = d === 1 ? `${MONTHS[m - 1].slice(0, 3)} 1` : String(d);
        const bdays = birthdaysOn.get(iso);
        if (bdays) {
          // Birthday: the date becomes a banner in the member's color. Several people on
          // one day split it into equal stripes of their colors, with just their names.
          const names = bdays.map((b) => b.name);
          const banner = el("span", "num birthday",
            names.length === 1 ? `🎂 ${names[0]}` : `🎂 ${joinNames(names)}`);
          banner.style.background = bdays.length === 1 ? bdays[0].color
            : `linear-gradient(90deg, ${bdays.map((b, i) =>
                `${b.color} ${(i * 100) / bdays.length}% ${((i + 1) * 100) / bdays.length}%`).join(", ")})`;
          banner.style.color = bdays[0].text;
          cell.append(banner);
        } else {
          cell.append(el("span", "num", label));
        }
        week.append(cell);
      }

      const layout = layoutWeek(ws, bars, items, capacity);
      for (const s of layout.bars) {
        const b = el("div", "ev bar");
        if (s.contLeft) b.classList.add("cont-left");
        if (s.contRight) b.classList.add("cont-right");
        b.style.gridColumn = `${s.col + 1} / span ${s.span}`;
        b.style.gridRow = String(s.row + 2);
        b.style.background = s.ev.color;
        b.style.color = s.ev.text;
        const prefix = s.ev.timed && !s.contLeft ? fmtTime(minutesOf(s.ev.start)) + " " : "";
        b.textContent = (s.contLeft ? "◂ " : "") + prefix + s.ev.summary;
        if (s.contRight) b.append(el("span", "arrow", "▸"));
        if (s.ev.endDay <= todayDays) b.classList.add("past");
        week.append(b);
      }
      for (const it of layout.items) {
        const i = el("div", "ev item");
        i.style.gridColumn = String(it.col + 1);
        i.style.gridRow = `${it.row + 2} / span ${it.lines}`;
        if (it.lines > 1) i.classList.add("two-line");
        i.style.background = it.ev.color;
        i.style.color = it.ev.text;
        i.style.gridTemplateColumns = `${it.ev.timeWidth}px minmax(0, 1fr)`;
        i.append(el("span", "t", fmtTime(it.ev.minute)), el("span", "s", it.ev.summary));
        if (it.ev.day < todayDays) i.classList.add("past");
        week.append(i);
      }
      for (const mo of layout.more) {
        const m = el("div", "more", `+${mo.count} more`);
        m.style.gridColumn = String(mo.col + 1);
        m.style.gridRow = String(mo.row + 2);
        week.append(m);
      }
      if (qrOn !== null && qrOn >= ws && qrOn < ws + 7) {
        const img = qrImage(weekHeight);
        img.style.gridColumn = String(qrOn - ws + 1);
        img.style.gridRow = "1 / -1";
        week.append(img);
      }
      weeks.append(week);
    }
  }

  // A person's circle: their picture ringed in their color, or their initial.
  function personDot(cls, m, done = false) {
    if (m.avatar) {
      const dot = el("span", `${cls} avatar`);
      dot.style.background = (done ? "linear-gradient(rgb(255 255 255 / .6) 0 0), " : "") +
        `url("${m.avatar}") center / cover no-repeat content-box, ${m.color}`;
      return dot;
    }
    const dot = el("span", cls, [...m.name][0].toUpperCase());
    if (!done) dot.style.background = m.color;
    dot.style.color = done ? m.color : m.text;
    return dot;
  }

  // A circle per person (see personDot). One person's is outlined, as it's on their own color;
  // those who are done move to the right. Finished chores are outlined instead of filled.
  function choreBar(c) {
    const bar = el("div", c.done ? "chore done" : "chore");
    if (!c.done) bar.style.background = c.color;
    bar.style.color = c.done ? c.color : c.text;
    const who = el("span", "who"), cls = c.members.length === 1 ? "initial solo" : "initial";
    for (const m of [...c.members].sort((a, b) => a.done - b.done)) {
      who.append(personDot(m.done ? `${cls} done` : cls, m, m.done));
    }
    bar.append(el("span", "name", c.chore), who);
    return bar;
  }

  function renderChores() {
    const list = $("chores");
    list.innerHTML = "";
    list.style.setProperty("--chore-scale", "1");
    if (!data.chores.length) {
      list.append(el("p", "empty", "No chores today"));
    }
    for (const c of data.chores) list.append(choreBar(c));   // finished ones come last
    // Specific-date chores in the next few days, under a heading per day (already in date order).
    if (data.upcoming_chores.length) {
      list.append(el("h3", "upcoming", "Upcoming:"));
      let day = null;
      for (const c of data.upcoming_chores) {
        if (c.date !== day) {
          day = c.date;
          list.append(el("h4", "due-day", new Date(`${day}T12:00`).toLocaleDateString("en-US", { weekday: "short" })));
        }
        list.append(choreBar(c));
      }
    }
    // Shrink to fit if there are many chores.
    let scale = 1;
    while (list.scrollHeight > list.clientHeight + 1 && scale > 0.55) {
      scale -= 0.05;
      list.style.setProperty("--chore-scale", scale.toFixed(2));
    }
  }

  // ----- Weather -----
  // Simple line icons (64x64). Drawn inline so no emoji font is needed on the Pi.
  const CLOUD = '<path d="M19 47h27a11 11 0 0 0 1-22 15 15 0 0 0-28-4 12 12 0 0 0 0 26z" fill="#94a3b8"/>';
  const SUN_SMALL = '<g stroke="#fbbf24" stroke-width="3" stroke-linecap="round"><circle cx="24" cy="22" r="8" fill="#fbbf24"/>' +
    '<path d="M24 6v4M24 34v4M8 22h4M36 22h4M12.7 10.7l2.8 2.8M32.5 30.5l2.8 2.8M12.7 33.3l2.8-2.8M32.5 13.5l2.8-2.8"/></g>';
  const MOON_SMALL = '<path d="M30 10a13 13 0 1 0 10 21 11 11 0 0 1-10-21z" fill="#64748b"/>';
  const ICONS = {
    clear: (day) => day
      ? '<g stroke="#fbbf24" stroke-width="3.5" stroke-linecap="round"><circle cx="32" cy="32" r="12" fill="#fbbf24"/>' +
        '<path d="M32 6v7M32 51v7M6 32h7M51 32h7M13.6 13.6l5 5M45.4 45.4l5 5M13.6 50.4l5-5M45.4 18.6l5-5"/></g>'
      : '<path d="M38 10a20 20 0 1 0 16 32 17 17 0 0 1-16-32z" fill="#64748b"/>',
    partly: (day) => (day ? SUN_SMALL : MOON_SMALL) + '<g transform="translate(6 8)">' + CLOUD + "</g>",
    cloudy: () => '<g transform="translate(0 2)">' + CLOUD + "</g>",
    fog: () => '<g transform="translate(0 -6)">' + CLOUD + '</g><g stroke="#64748b" stroke-width="3.5" stroke-linecap="round"><path d="M12 50h40M18 57h28"/></g>',
    rain: () => '<g transform="translate(0 -6)">' + CLOUD + '</g><g stroke="#60a5fa" stroke-width="3.5" stroke-linecap="round"><path d="M22 48l-3 8M33 48l-3 8M44 48l-3 8"/></g>',
    snow: () => '<g transform="translate(0 -6)">' + CLOUD + '</g><g fill="#60a5fa"><circle cx="21" cy="52" r="3"/><circle cx="32" cy="57" r="3"/><circle cx="43" cy="52" r="3"/></g>',
    thunder: () => '<g transform="translate(0 -6)">' + CLOUD + '</g><path d="M34 40l-9 13h7l-4 10 12-15h-7l4-8z" fill="#fbbf24"/>',
  };

  function renderWeather() {
    const box = $("weather");
    const w = data.weather;
    if (!w) { box.hidden = true; return; }
    box.hidden = false;
    box.innerHTML = "";
    const top = el("div", "wx");
    const icon = el("div", "wx-icon");
    icon.innerHTML = `<svg viewBox="0 0 64 64" aria-hidden="true">${(ICONS[w.icon] || ICONS.cloudy)(w.is_day)}</svg>`;
    // Icon, temperature, then the details in a column to the right.
    const info = el("div", "wx-info");
    info.append(el("div", "wx-label", w.label), el("div", "wx-details", `H ${w.high}°  L ${w.low}°`));
    if (w.precip != null) info.append(el("div", "wx-details", `${w.precip}% rain`));

    top.append(icon, el("div", "wx-temp", `${w.temp}°`), info);
    box.append(top);
  }

  // ----- Photo slideshow -----
  // Shuffled order, one photo per interval; the order is kept across polls and rebuilt only
  // when the album contents change. The server downloads a photo the first time it's asked
  // for. Two kinds of failure:
  //   - The album can't be reached (no internet; the server answers 503, or doesn't answer):
  //     show the next photo the server already has cached instead, so during an outage the
  //     slideshow keeps cycling through the cache.
  //   - Just this photo can't be fetched (422: no download link, unreadable file): skip it
  //     and try the next one in the order, up to MAX_SKIPS in a row. Skipped photos are
  //     tried again when the album changes or the page reloads.
  const MAX_SKIPS = 10;
  let photoOrder = [], photoIdx = -1, photoTimer = null, photoKey = "", photoInterval = 0;
  let photoShown = null, photoLoading = false, photoWasOff = false;

  function shuffle(list) {
    for (let i = list.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [list[i], list[j]] = [list[j], list[i]];
    }
    return list;
  }

  // Fetch a photo -> a loaded <img> (its src a blob: URL), or throw "offline" / "bad".
  // fetch() rather than <img src> so the server's status code can be seen; no-store makes
  // the browser ask the Pi every time, so the Pi knows what was shown recently.
  async function fetchPhoto(item) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 90000);    // never get stuck waiting
    let blob;
    try {
      const resp = await fetch(item.url, { cache: "no-store", signal: ctrl.signal });
      if (!resp.ok) throw resp.status === 503 ? "offline" : "bad";
      blob = await resp.blob();
    } catch (err) {
      throw err === "bad" ? "bad" : "offline";             // network error, timeout, 503
    } finally {
      clearTimeout(timer);
    }
    const img = new Image();
    img.alt = "";
    img.src = URL.createObjectURL(blob);
    try {
      await img.decode();
    } catch {
      URL.revokeObjectURL(img.src);
      throw "bad";
    }
    return img;
  }

  // Each photo goes into a new <img>, which fades in over the old one; the old one is
  // then removed.
  function showImg(img, item) {
    if (!photoOrder.length) return;  // the albums were removed while it loaded
    const box = $("photo");
    const old = Array.from(box.querySelectorAll("img"));
    box.append(img);
    box.hidden = false;
    void img.offsetWidth;            // start the fade from opacity 0
    img.classList.add("on");
    for (const o of old) {
      o.classList.remove("on");
      setTimeout(() => { o.remove(); URL.revokeObjectURL(o.src); }, 2000);
    }
    photoShown = item.id;
    item.cached = true;
    if (!statsTimer) setStats(false);                        // the stats' turn is over
  }

  // Show `item`; on failure call onFail("offline" | "bad").
  async function loadPhoto(item, onFail) {
    photoLoading = true;
    let img;
    try {
      img = await fetchPhoto(item);
    } catch (why) {
      photoLoading = false;
      onFail(why);
      return;
    }
    photoLoading = false;
    showImg(img, item);
  }

  // Next photo after the current position, skipping ones that couldn't be fetched (and,
  // with cachedOnly, ones the server doesn't have and the one on screen). Moves to it.
  function advance(cachedOnly) {
    for (let step = 1; step <= photoOrder.length; step++) {
      const i = (photoIdx + step) % photoOrder.length;
      const item = photoOrder[i];
      if (item.bad) continue;
      if (cachedOnly && (!item.cached || item.id === photoShown)) continue;
      photoIdx = i;
      return item;
    }
    return null;
  }

  // No photos are fetched while the screen is off (night, vacation): the slideshow waits.
  const screenOff = () => data && data.screen_on === false;

  function nextPhoto() {
    if (!photoOrder.length || photoLoading || screenOff()) return;
    tryPhoto(0);
  }

  function tryPhoto(skipped) {
    const item = advance(false);
    if (!item) return;                                      // every photo failed: keep the current one
    loadPhoto(item, (why) => {
      item.cached = false;
      if (why === "bad") {
        item.bad = true;
        if (skipped + 1 < MAX_SKIPS) tryPhoto(skipped + 1);
        return;
      }
      const fallback = advance(true);
      if (fallback) loadPhoto(fallback, () => { fallback.cached = false; });
      // nothing cached: keep the current photo up
    });
  }

  function renderPhotos() {
    const box = $("photo");
    const p = data.photos;
    if (!p || !p.items.length) {
      clearInterval(photoTimer); photoTimer = null; photoKey = ""; photoOrder = []; photoShown = null;
      clearTimeout(statsTimer); statsTimer = null;
      for (const img of box.querySelectorAll("img")) { img.remove(); URL.revokeObjectURL(img.src); }
      setStats(Boolean(data.chore_stats));                   // no photos: the stats have the space
      return;
    }
    if (!data.chore_stats) {
      clearTimeout(statsTimer); statsTimer = null;
      setStats(false);
    }
    const seconds = cfg.photoSeconds || p.interval_seconds;
    const key = p.items.map((i) => i.id).join(",");
    const waking = photoWasOff && !screenOff();
    photoWasOff = screenOff();
    if (key === photoKey) {
      // Same photos: just refresh which ones the server has cached.
      const cached = new Map(p.items.map((i) => [i.id, i.cached]));
      for (const item of photoOrder) item.cached = cached.get(item.id);
    } else {
      const order = shuffle(p.items.map((i) => ({ ...i })));
      const keep = photoShown == null ? -1 : order.findIndex((i) => i.id === photoShown);
      if (keep >= 0) [order[0], order[keep]] = [order[keep], order[0]];
      photoOrder = order;
      photoIdx = keep >= 0 ? 0 : -1;
      photoKey = key;
      if (keep < 0) nextPhoto();
    }
    if (waking) nextPhoto();                                 // screen back on: show a fresh photo
    const changed = seconds !== photoInterval;
    photoInterval = seconds;
    if (!statsTimer && (changed || !photoTimer)) startPhotoTimer();
  }

  function startPhotoTimer() {
    clearInterval(photoTimer);
    photoTimer = setInterval(photoTurn, photoInterval * 1000);
  }

  // ----- Chore stats -----
  // They share the photo area. Without photos they're always up. With photos they take over at
  // the first photo change at least STATS_EVERY after they last came up (or the page loaded),
  // then the next photo follows. Timed with performance.now(): the Pi's clock can jump at boot.
  const STATS_EVERY = cfg.statsSeconds || 30 * 60;
  let statsTimer = null;              // set while the stats have their turn between photos
  let statsLast = performance.now();

  function photoTurn() {
    if (screenOff()) return;
    const waited = (performance.now() - statsLast) / 1000 + 1;   // +1: timers aren't exact
    if (data.chore_stats && waited >= STATS_EVERY) startStats();
    else nextPhoto();
  }

  function startStats() {
    statsLast = performance.now();
    clearInterval(photoTimer); photoTimer = null;
    const seconds = cfg.statsSeconds ? photoInterval : statsHoldSeconds(photoInterval);
    statsTimer = setTimeout(endStats, seconds * 1000);
    setStats(true);
    renderStats();
  }

  function endStats() {
    statsTimer = null;
    startPhotoTimer();
    nextPhoto();                      // showImg() hides the stats once the photo is ready
    // If it's slow or can't be fetched, go back to the last photo. If there's never been one,
    // the stats stay up.
    setTimeout(() => { if (!statsTimer && photoShown != null) setStats(false); }, 10000);
  }

  function setStats(on) {
    const box = $("photo");
    box.classList.toggle("stats-on", on);
    box.hidden = !on && photoShown == null;
  }

  function renderStats() {
    const box = $("stats");
    box.innerHTML = "";
    if (!data.chore_stats) return;
    const body = el("div", "stats-body");
    // The number column fits the longest streak, so every bar starts at the same place.
    body.style.setProperty("--digits", Math.max(...data.chore_stats.map((s) => String(s.streak).length)));
    body.append(el("h3", "", "Streaks"));
    for (const s of data.chore_stats) {
      const row = el("div", "streak-row"), track = el("div", "streak-track"), bar = el("div", "streak-bar");
      bar.style.setProperty("--at", streakAt(s.streak));
      bar.style.background = s.color;
      bar.append(personDot("stat-dot", s));
      track.append(bar);
      row.append(el("span", "streak-days", s.streak), track);
      body.append(row);
    }
    const recent = el("div", "recent-row");
    for (const s of data.chore_stats) {
      const one = el("span", "recent-one");
      one.append(personDot("stat-dot", s), el("span", "", s.percent == null ? "–" : `${s.percent}%`));
      recent.append(one);
    }
    body.append(el("h3", "recent", "Last 2 weeks"), recent);
    box.append(body);
    // Shrink to fit a big family.
    const room = box.clientHeight - parseFloat(getComputedStyle(box).paddingBottom);
    for (let scale = 0.95; room > 0 && body.offsetHeight > room && scale > 0.4; scale -= 0.05) {
      body.style.setProperty("--stats-scale", scale.toFixed(2));
    }
  }

  // ----- Theme (season / holiday colors) -----
  function renderTheme() {
    const t = data.theme;
    if (!t) return;
    const rs = document.documentElement.style;
    rs.setProperty("--theme-bg", t.bg);
    rs.setProperty("--theme-accent", t.accent);
    rs.setProperty("--theme-secondary", t.secondary);
  }

  function render() {
    if (!data) return;
    renderTheme();
    renderClock();
    renderWeather();
    renderCalendar();
    renderPhotos();
    renderChores();
    renderStats();   // last: the chores decide how much room is left
  }

  // ----- Data -----
  function apiUrl() {
    if (cfg.themePreview) return `${cfg.apiUrl}?theme_preview=${encodeURIComponent(cfg.themePreview)}`;
    if (!overrides) return cfg.apiUrl;
    if (firstLoad) return cfg.apiUrl + location.search;
    const n = simNow();
    return `${cfg.apiUrl}?date=${localIso(n)}&time=${pad(n.getHours())}:${pad(n.getMinutes())}`;
  }

  async function load() {
    if (loading) return;
    loading = true;
    try {
      const resp = await fetch(apiUrl(), { cache: "no-store" });
      if (!resp.ok) throw new Error(resp.status);
      const d = await resp.json();
      if (version && d.version !== version) { location.reload(); return; }
      version = d.version;
      offsetMs = new Date(d.now).getTime() - Date.now();
      data = d;
      firstLoad = false;
      $("status").hidden = true;
      render();
    } catch (err) {
      $("status").hidden = false; // keep showing the last good data
    } finally {
      loading = false;
    }
  }

  // Between full refreshes, pick up chores checked off on a phone.
  async function pollChores() {
    if (!data || loading) return;
    try {
      const resp = await fetch(apiUrl().replace(cfg.apiUrl, cfg.choresApiUrl), { cache: "no-store" });
      if (!resp.ok) return;
      const d = await resp.json();
      if (loading || d.today !== data.today) return; // a full refresh is bringing newer data
      if (JSON.stringify(d.chores) === JSON.stringify(data.chores)) return;
      data.chores = d.chores;
      renderChores();
      if (data.chore_stats) load();   // a streak may have changed
    } catch (err) { /* load() reports connection problems */ }
  }

  function tick() {
    if (!data) return;
    renderClock();
    if (localIso(simNow()) !== data.today) load(); // midnight: new day, new chores
  }

  applySize();
  addEventListener("resize", () => { applySize(); render(); });
  load();
  setInterval(load, cfg.refreshSeconds * 1000);
  setInterval(pollChores, CHORE_POLL_SECONDS * 1000);
  setInterval(tick, 1000);
})(typeof window !== "undefined" ? window : globalThis);
