# Family Calendar & Chore Board: Plan

## Context
A Raspberry Pi wired to a monitor acts as a family wall display. The left part of the screen (75% to start) shows a month calendar built from ICS feeds. The right part shows today's chores. Family members, calendars and chores are managed from a web admin page that other devices on the home network can reach. The Pi starts straight into the display when it powers on.

## Decisions so far
| Topic | Decision |
|---|---|
| Stack | Python 3 + Flask + SQLite, with plain HTML/CSS/JS (no build step) |
| Calendar view | Rolling weeks: **the top row is always the current week** (Sun–Sat), then the following weeks. 5 rows by default (`calendar_weeks` in `settings.toml`, 2–8) |
| Admin auth | One shared PIN, kept in a session cookie |
| Cyclical rotation | Moves to the next person on each scheduled day (one or more weekdays chosen per chore) |
| Non-cyclical chores | Shown on specific calendar date(s), with every assignee listed, and as "Upcoming" for the 3 days before |
| Display | Chromium in kiosk mode at `http://localhost:5000/display`. No touchscreen, so the display is read-only |
| Checking off chores | From a phone at `/chores`, reached by a QR code on the calendar. Each member signs in with their own PIN and sees only their chores; the admin PIN shows everyone's |
| Screen schedule | Monitor off from 11:00 pm to 6:30 am (set in `settings.toml`), and during vacations |
| Vacations | Entered on the admin Calendars page. Shown as events in the shared color. Screen off from noon on the first day to noon on the last; chores paused on every day in between, inclusive |
| Layout split | 75/25, set in `settings.toml` (no UI for now) |
| Weather | Open-Meteo (free, no API key), at the top of the chore column. Today only: temperature, conditions, high/low, chance of rain. The location is typed on the admin Weather page and stored in the DB |
| Photos | Slideshow in the **bottom 20% of the side column**, from public **iCloud Shared Albums** (Public Website on) and **Google Photos shared-link albums**, added on the admin Photos page. Whole photo shown with transparent bars, never cropped. Changes every **10 min** by default (set on the Photos page). Videos skipped. No direct upload. **Fetched on demand**: only the 30 most recently shown photos are kept on the Pi; in an outage the display cycles through those |
| Theme | Light display. Colors follow the **seasons**; the months of **Halloween, Thanksgiving, Christmas and Easter** take that holiday's colors for the whole month; one-day holidays (New Year's Day/Eve, Valentine's, St. Patrick's, Mother's/Father's Day, 4th of July) get theirs on the day. Computed from the date (no outside service). The admin **Theme** page shows the next 12 months and lets any month be changed |
| Remote access | SSH over WiFi, enabled in Raspberry Pi Imager |
| Code updates | Automatic, every night at 3:00 am, from the GitHub repo the Pi was cloned from, normally the family's own fork (plus a manual `update.sh` run) |
| Data location | `~/family-calendar-data/` (outside the repo), backed up nightly. Override with `FAMCAL_DATA_DIR` |
| Local dev | Same app runs on the Mac. Open `/display` in a normal browser |

## Architecture
```
Raspberry Pi
 ├─ systemd: family-calendar.service  → Flask app (gunicorn) on 0.0.0.0:5000
 │     ├─ /display          kiosk page (no PIN needed, read-only)
 │     ├─ /chores           phone page for checking off chores (each member's own PIN)
 │     ├─ /admin/...        member / calendar / chore management (PIN)
 │     ├─ /api/...          JSON endpoints
 │     ├─ /healthz          used by the auto-updater
 │     └─ background jobs   ICS feeds every 15 min, weather every 30 min,
 │                          photo album lists every 60 min (photos fetched when shown)
 ├─ desktop autostart → chromium --kiosk http://localhost:5000/display
 ├─ timer 3:00 am → update.sh (git pull from GitHub, restart, roll back on failure)
 └─ ~/family-calendar-data/  app.db, settings.toml, photos/, backups/, update.log
```

## Project layout
```
family-calendar/
  family-calendar-plan.md
  app/
    config.py          loads ~/family-calendar-data/settings.toml over built-in defaults
    weather.py         Open-Meteo fetch + cache
    photos.py          shared-album readers (iCloud, Google), download + resize, sync
    themes.py          season / holiday color themes, holiday dates, month overrides
    screen.py          monitor on/off schedule, nightly and vacations (deploy/screen.sh, photo pause)
    __init__.py        Flask app factory, config, scheduler start
    db.py              SQLite connection + schema creation
    models.py          data access helpers
    colors.py          color-distance check (CIEDE2000)
    ics.py             fetch + parse + expand recurring events
    chores.py          compute today's chore assignments
    auth.py            PIN check decorator
    avatars.py         members' pictures: crop and shrink an upload
    routes/
      display.py       /display, /chores, their JSON API, the chores QR code
      admin.py         admin pages + form handlers
    templates/         base.html, display.html, chores.html, admin/*.html
    static/            css/, js/ (display.js polls the API; chore.css styles chore bars on both pages)
  deploy/
    family-calendar.service
    kiosk-autostart.sh
    install.sh
    update.sh                  pull + install + restart + health check + rollback
    record_chores.py           nightly: save yesterday's missed chores (run by update.sh)
    backup.sh                  SQLite online backup into backups/ (nightly keeps 14, pre-update keeps 5)
    leds.sh                    Pi power/activity lights on|off (installed as /usr/local/sbin/family-calendar-leds)
    (install.sh writes the user timers family-calendar-backup (2:30 am) and
     family-calendar-update (3:00 am), and /etc/sudoers.d/family-calendar so update.sh
     can restart/stop the app and screen.sh can switch the lights without a password)
    settings.example.toml      template copied to the data dir on install
  scripts/
    dev.sh             start the dev server with dev-data/ and debug options on
    seed_dev.py        fill dev-data/ with sample members, chores, calendars (--reset to start over)
  tests/fixtures/      sample.ics, open-meteo.json
  dev-data/            (git-ignored) local DB + settings.toml
  requirements.txt     flask, gunicorn, requests, icalendar, recurring-ical-events, APScheduler, Pillow, segno (QR code)
  tests/
```

## Data model (SQLite)
- **vacations**: id, name, start_date, end_date (ISO dates, both days included; migration 9)
- **members**: id, name, color (hex), sort_order, birthday (ISO date or NULL; migration 6), pin_hash (the member's own PIN, NULL until chosen; migration 11), is_admin (migration 12), stats_on_display (migration 13), avatar (a random code, new for every picture; NULL for none; migration 14)
- **avatars**: member_id, image (256 px square JPEG; migration 14). In the database, so backups include them
- **calendars**: id, name, url, member_id (FK, NULL = shared calendar), enabled, last_fetched (last success), last_error. Shared calendars have no color of their own (migration 10)
- **`shared_color` setting**: the one color for shared calendars, shared chores and vacations (Members page). Migration 10 seeded it from the first shared calendar's color; gray (`models.DEFAULT_SHARED_COLOR`) until chosen
- **events_cache**: calendar_id, uid, start, end, all_day, summary (rebuilt on each fetch)
- **chores**: id, name, cyclical (bool), weekdays (cyclical only: CSV of 0–6, Mon = 0), start_date + rotation_offset (cyclical: rotation anchor), date (non-cyclical only: one date per chore), active
- **chore_assignees**: chore_id, member_id, position (rotation order)
- **chore_history**: date, chore_id, member_id (the three together are the key), chore_name, member_name, completed_at (empty = missed). One row per person per chore per day. No foreign keys: it's kept when a chore or member is deleted, so those two tables never reuse an id
- **settings**: key/value, only `admin_pin_hash` for now (everything else lives in `settings.toml`)
- The DB file lives at `~/family-calendar-data/app.db`, never inside the repo.

## Features

### 1. Family members (`/admin/members`)
- Add, edit and delete members. Each has a name and an `<input type="color">` color picker.
- **Color rule:** a color is rejected when its CIEDE2000 ΔE to any other member's color is below `color_min_distance` (20 to start, adjustable). The check runs on the server, and also live in the browser so the conflict shows up while the user picks.
- Deleting a member who still has calendars or chores asks for confirmation. Their chores are then reassigned or removed.
- **Birthdays** (added 2026-12-07): an optional birthday (date picker; no future dates) on the add and edit forms, shown on the member list as "🎂 Mar 4, 2014".
  - `/api/display` returns `birthdays` ([{date, name, color, text}] for the grid; `models.birthdays_between`, with Feb 29 on Feb 28 in other years). These aren't events.
  - **Day banner** (changed 2026-12-07, replacing the first version's glowing event): the day's date row becomes a banner in the member's color reading "🎂 Alex's Birthday", with the cake in place of the date number. It uses no event lines.
    - Several people on one day split the banner into equal stripes of their colors and read "🎂 Blair & Casey". The text color is the first person's.
    - The Pi needs `fonts-noto-color-emoji` for the cake (`install.sh` installs it).
  - On the day, the header date is replaced by "Happy Birthday, <Name>!!!" in deep gold with a gold glow. Several people join as "A & B" or "A, B & C". The API's `birthdays_today` drives this.
  - Not on the display: age or year.

### 2. Calendars (`/admin/calendars`)
- Add an ICS URL with a name, and pick a member **or "Shared"**. Accept `webcal://` (iCloud) and rewrite it to `https://`.
- **Shared calendars** (e.g. a family calendar) use the **shared color** (changed 2026-12-21; they used to pick their own). It's set in a "Shared color" card on the Members page (`POST /admin/members/shared`), and the distinctness rule covers it and the member colors in both directions, once a shared color has been chosen (the default gray doesn't block anyone).
- A "Test" button fetches and parses the feed before saving and shows the next 5 events. Help text explains where to find the link in Google ("Secret address in iCal format") and iCloud (Public Calendar). Error messages include tips for each provider.
- The feed is loaded straight after saving. Each calendar shows when it last updated, its event count and any error. There are Refresh / Refresh all buttons and a "Show on the display" toggle. Lists hide the secret part of the link.
- Events are converted to the Pi's local time zone. Repeating events are expanded, including skipped and moved instances. Cancelled events are dropped. The cache covers last month through the end of the month after next. If a fetch fails, the previous events are kept.
- Events are drawn in the owning member's color, or the shared color.
- **Vacations (added 2026-12-20):** a card at the bottom of the page: name, first and last day; list with Edit and Delete (not started) or End today (in progress); past ones collapsed.
  - Shown in `/api/display` as all-day events, `who` "Vacation", in the shared color.
  - **Screen:** off from noon on the first day to noon on the last (`screen.on_vacation`), on top of the nightly schedule (`screen.screen_on_at`). `python -m app.screen` reads the vacations from the database read-only, and falls back to the nightly schedule if it can't.
  - **Chores:** every day from first to last is skipped: `chores.py` functions take a `skip` set, so rotating chores don't count those days as turns, and `chores_for_day` returns nothing. Specific-date chores on those days are hidden (also from Upcoming), and the history records nothing.
  - **The past is fixed** (rotations count past turns): no start before today; once started (first day before today), the first day can't change, the last day can't be before today, and it can't be deleted. End today sets the last day to today. Enforced in `models`, not only the form.

### 3. Chores (`/admin/chores`)
- Create or edit a task: name, one or more assignees (checkboxes, reordered with ▲/▼ buttons; top to bottom is the turn order), and a **Rotating / Specific date** choice. The type can't change after creation.
- **Cyclical:** pick one or more weekdays (e.g. Mon only, or Mon/Wed/Fri). The chore shows only on those days, and the rotation moves on **per occurrence**, not per calendar day:
  - `n = count of scheduled weekdays from start_date up to (not including) today`
  - `today's assignee = assignees[(rotation_offset + n) % len(assignees)]` (only computed when today is a scheduled weekday)
  - A **Next up** picker on the form sets who takes the next scheduled day. It defaults to the first person for a new chore, and to whoever is currently next when editing.
  - Example: Monday-only with [A, B, C] gives A, B, C, A… on consecutive Mondays.
  - Saving an edit re-anchors (`start_date` = today, `rotation_offset` = Next up's position), so the rotation never jumps. Deleting a member re-anchors too: if it was their turn next, the following person takes it.
  - The admin list shows each rotating chore's next 4 turns.
- **Specific date (non-cyclical):** the add form accepts one or more dates, and **each date is saved as its own separate chore** (edited or deleted on its own). It shows on its date, as one bar for everyone assigned, and under "Upcoming:" for the 3 days before. Admin lists upcoming ones by date, and past ones in a collapsed "Past" section.

### 4. Display (`/display`)
- CSS grid with two columns: `CALENDAR_WIDTH_PCT`% (75) and the rest. Full screen, **light theme** throughout (calendar and side column), colored by the current theme (see Theme below). **It hangs in the kitchen and people walk up to read it**, so compact type and more detail per day beat big text readable from across the room.
- **Left:** rolling week grid. **The top row is always the current week**, weeks start on Sunday, and there are `calendar_weeks` rows (5). Today is highlighted and earlier days this week are dimmed. Days outside the current month are lightly shaded, and the 1st is labeled ("Dec 1"). The header shows **today's date** ("Wednesday, December 2") on the left and a **12-hour** clock on the right. There's no color legend.
  - **Continuous bars:** all-day events, and timed events lasting 24 h or more across days, are single bars spanning their days. A bar crossing a week boundary continues on the next row with a flat edge and arrow. Overlapping bars stack in separate rows.
  - **Other timed events** are colored pills on their start day, with **two columns: time | title**. Both are left-aligned. Each day's time column is as wide as the widest time on that day, so titles within a day start at the same edge with no wasted gap, and long titles wrap inside the title column. An overnight event, like 10 pm–1 am, stays on its first day. **Titles that don't fit on one line wrap to two** (measured per title, and the layout reserves two lines for them).
  - **Events show their own title, not the calendar's name.** Many feeds start every title with the calendar name ("PLD Soccer - Varsity Practice"). The display drops that leading prefix ("Varsity Practice"), since the color already shows whose it is. Stored titles are unchanged. PlayMetrics feeds start every title with the team name instead ("B2009/10 Gold - Practice"), so for calendars from playmetrics.com the display also drops everything up to the first " - " ("Practice").
  - **Overflow:** each week row fits as many lines as the screen allows. The last line is kept free so a crowded day shows "+N more", which also counts bars that didn't fit.
- **Right, top: weather widget.** One row: condition icon, current temperature, then a column with the conditions, high/low, chance of rain and the place name. Current temperature, an icon for the conditions (inline SVG, so no emoji font is needed on the Pi), today's high/low, chance of rain, and the place name. The server fetches it from Open-Meteo every 30 min and caches it in the DB. If a fetch fails, the last good data stays up. After 90 min it says "as of 1:15 PM", and after 12 h it's hidden rather than showing misleading data. Units come from `weather_units` in `settings.toml` (°F).
- **Right, bottom: photo slideshow.** The bottom 20% of the screen height, edge to edge across the side column (`--k-photo` in `display.css`). Each photo is shown whole (`object-fit: contain`, transparent bars showing the column behind) and crossfades to the next. The order is shuffled and kept across the 60 s polls; it is reshuffled only when albums change, and the current photo stays up if it's still there. With no photos the area is hidden and the chores use the whole column. Each photo is fetched with `fetch()`, so the display can see the status code, and goes into a new `<img>` that fades in over the old one. Two kinds of failure (changed 2026-12-03): **no connection** (503, a network error or a 90 s timeout) shows the next photo the Pi has cached instead, so during an outage it cycles through the cache and the missing photos are tried again on their turn. **Just this photo** (422: no download link, an unreadable file) skips to the next photo in the order, up to 10 in a row. Skipped photos are marked bad and left out until the album changes or the page reloads. Dev only: `?photo_seconds=5` speeds it up.
- **Photos (`/admin/photos`):** works like Calendars: paste a shared album link, **Test** (shows the album title and photo count and fills in the name), name, add. Each album shows when it was last checked, photos downloaded / in the album, videos skipped and any error, with Refresh, Edit (rename, change link, hide) and Delete. A "Change photo every N minutes" setting (1–1440, default 10) is stored in the DB.
  - **iCloud:** the same requests icloud.com's shared-album web page makes (`webstream` for the list, then `webasseturls` for download links, 25 at a time), including Apple's 330 redirect to the album's server. Undocumented but long-stable. This is for the classic `www.icloud.com/sharedalbum/#<token>` links.
  - **iCloud, iOS 27+ links** (`photos.icloud.com/shared/album/<id>`): these albums live in CloudKit, and the old service doesn't know them. Same approach as the new web page: `records/resolve` on CloudKit's public database turns the link's ID into the album's zone, server and a temporary anonymous token (about 20 min), then `records/query` with the `CPLAssetAndMasterByAssetDateWithoutHiddenOrDeleted` index lists the photos newest first, 200 per page. Each photo is a `CPLAsset` (date, edits) plus a `CPLMaster` (files); both record names are stored. Download links expire, so on demand the Pi resolves again and runs `records/lookup` on the two records for a fresh link, preferring the edited version (`resJPEGMedRes` on the asset), then the master's `resJPEGMedRes` (about 1536×2048, already upright). Small photos (about 2048 px or less, e.g. saved from messages) have no medium or full version, and PNG screenshots have only `resJPEGLargeRes`. So the fallbacks are `resJPEGLargeRes`, then `resOriginalRes` when `resOriginalFileType` is JPEG or PNG; HEIC can't be read. Found 2026-12-03: 52 of 213 photos in the real album had no link, so the display kept falling back to already-cached photos. Fixed, and all 213 now get a link. The resolve reply also names the album's owner; nothing from it is stored. Both link styles use provider `icloud`; the link's form picks the reader.
  - **Google Photos:** reads the album list out of the shared page's embedded data (`AF_initDataCallback`). No official API exists for this since March 2025, so a page change by Google can break it; only the first few hundred photos of a huge album are visible this way.
  - **On demand:** the hourly sync stores only each album's photo list (IDs plus which version to fetch; for iCloud, also the album's server). When the display asks for `/photos/<id>.jpg` and it isn't cached, the Pi downloads that one photo, rotates it upright, shrinks it to fit 1280 px and saves a JPEG under `~/family-calendar-data/photos/<album>/`. It keeps the **30 most recently shown** (`CACHE_SIZE` in `photos.py`, about 5 hours at 10 min, roughly 8 MB) and deletes older ones, but only after a new download succeeds, so an outage never empties the cache. If a download fails, the route returns 503 when the service couldn't be reached (`AlbumUnreachable`: no connection, a timeout, an HTTP 5xx or 429) and 422 for any other `AlbumError` (a problem with this photo). The display falls back to a cached photo for 503 and moves on to the next photo for 422. Photos removed from an album are dropped on the next sync. At most the newest 5000 photos per album are listed.
  - Served at `/photos/<id>.jpg` (no PIN, like the display; the display adds `?v=` so each showing reaches the Pi and counts as recent). Anyone with an album's link can see it, so use an album made for the display.
- **Theme (`/admin/theme`):** a theme is three colors: background tint, highlight (today's outline and fill, today's number) and headings (today's date, "Today's Chores"). `display.css` mixes every other shade from these with `color-mix()`: day cells, other-month shading, past days, grid lines and the side column tint. `/api/display` sends today's theme and `display.js` sets `--theme-bg/-accent/-secondary`.
  - **Choosing a day's theme:** a one-day holiday wins on its day (can be turned off). Otherwise the month's theme: an admin override for that month, else automatic. Automatic means the major holiday's theme if the month has one (Easter is computed, so it's March or April), else the season (Dec–Feb winter, Mar–May spring, Jun–Aug summer, Sep–Nov fall). Mode **Off** = plain white all year.
  - **Admin page:** today's theme, the Auto/Off and one-day-holiday options, and a card for each of the next 12 months. Each card has a mini calendar in its colors, the theme name (marked "changed" if overridden), the holiday date and that month's one-day holidays. **Change** picks another theme and/or adjusts the three colors, with a live preview on the card. **Reset** returns to automatic. **Preview** opens the display in that month's colors (`/display?theme_preview=YYYY-MM`).
  - Overrides are stored per month (`YYYY-MM`) in the settings table, so moving holidays like Easter work year to year. Holidays are US; seasons are northern hemisphere.
- **Weather location (`/admin/weather`):** search by city or ZIP (Open-Meteo's geocoding, so only the search text is sent) and pick from the matches, or enter coordinates by hand. It's stored in the DB settings table. With no location set, the widget is hidden. There are Refresh and Remove buttons, and the admin home shows the current temperature.
- **Right, below: "Today's Chores".** Each chore line is a **solid bar in the member's color** showing the task name and the member's circle (picture or initial), outlined in the bar's text color so it stands out (their name until 2026-12-28). A non-cyclical chore with several people is one bar in the shared color (Members page; gray until chosen), with a circle per person in their own color (changed 2026-12-16). Text is black or white, whichever contrasts better with the bar color. The same rule applies to calendar events and the admin pills. `colors.text_color_for` uses **APCA** contrast (changed 2026-12-07): the WCAG 2 ratio picked black on saturated mid-tones such as rgb(235,25,75), where white is much easier to read.
- `display.js` polls `/api/display` every 60 s. At midnight it fetches straight away, so the chore rotation moves on and the month changes.
- **Reload after a restart:** the API returns a version ID that changes on every restart, so the kiosk reloads itself after an update.
- **Offline:** if the server can't be reached, the last data stays on screen with a small "Can't reach the server" notice.
- Today's chores, sorted by chore name, unfinished first. Finished ones (chore crossed out, outlined in the person's color or the shared color instead of filled) are at the bottom of the list, above "Upcoming:". Bars shrink to fit if there are many.
- **Finished shared chores:** people who are done move to the right, with a pressed-in circle (60% lighter than the bar, inset shadow) and the initial in their color. The chore counts as finished once everyone is done.
- `display.js` also polls `/api/chores` every 10 s and redraws just the chores when they change, so checks show up quickly.
- **QR code for `/chores`:** in the bottom-right corner of the last day with no events (`qrDay` in `display.js`; multi-day events count on every day, birthdays don't). If every day has events, the day with the fewest. It encodes the Pi's IP address, looked up on each refresh, because the kiosk only knows `localhost` and `.local` names don't resolve on every network. Hidden when the Pi has no network.
- **"Upcoming:" (added 2026-12-16):** under today's list, specific-date chores due in the next 3 days (`UPCOMING_CHORE_DAYS` in `routes/display.py`), grouped under a weekday heading (Mon, Tue, …), soonest first. On the day itself a chore moves to the regular list. Rotating chores aren't included, and the section is hidden when empty.

### 4b. Checking off chores (`/chores`, added 2026-12-16)
- **Signing in** (added 2026-12-27): `/chores` lists the members as buttons in their colors, plus Admin (the admin PIN). A member without a PIN creates one. `POST /chores/sign-in` returns a signed token, which the phone keeps in local storage (never the PIN) and sends as `Authorization: Bearer`. It holds the member's id and a fingerprint of the PIN's hash, so changing or removing a PIN signs their phones out. Member tokens don't expire; admin tokens last 30 days. Five wrong PINs lock that member out for a minute, per device.
- `chores.js` loads the rest from `/chores/view`: a bar with the person's name, their chores and their stats (streak, last 14 days, this month). The admin sees everyone's. The server checks the token when saving too: members can only change their own chores, the admin anyone's.
- **Admin members** (`is_admin`, switched on the member's Edit page): a general role, meant for future pages too. Any page for members can use `auth.signed_in_user()` and `auth.is_admin()`, and the same saved token. On the chores page an admin member gets the admin view, with their name in the bar and their own chores and stats first. It's looked up on every request, so changes apply at once. Only a member with a PIN can be an admin, and removing the PIN removes it, because anyone can choose a PIN for a member without one. `/admin` still needs the admin PIN.
- **Pictures** (added 2026-12-28): members choose their own at the bottom of the page (`/chores/picture`), the admin anyone's on their Edit page. `cropper.js` opens between choosing and saving: drag, pinch or zoom the photo inside a circle, and only that square is uploaded (the original isn't kept). `avatars.make_avatar` then shrinks it and drops the photo's details; it also turns photos upright and crops the middle, for admin uploads without JavaScript. Where a circle had an initial it shows the picture instead, ringed in the member's color; on a finished part of a shared chore it's faded. `/avatars/<id>.jpg` needs no PIN, like the display. Its address includes the code in `members.avatar`, so browsers cache it until the picture changes.
- **Today's Chores:** a checkbox and a chore bar per row. For the admin, a shared chore gets one row per person, in that person's color. Checked chores are crossed out and keep their place in the list.
- **Tomorrow's Chores:** read-only, drawn as the display would draw that day (shared chores combined).
- Each tap saves straight away (`PUT /api/chores/<id>/done`). If it can't be saved, the box flips back with a message. The server only accepts today's date and a person who has that chore today, so a page left open overnight refreshes instead of marking the wrong day. The page also refreshes when the phone comes back to it.
- The API takes JSON only, so another website can't submit it from someone's browser.

### 4c. Chore history (added 2026-12-17)
- Checking a chore saves its `chore_history` row right away; unchecking deletes it. At 3:00 am `models.record_chore_history` adds a missed row for each of **yesterday's** chores not checked off, using the chore list as it stands then. So a chore deleted during the day doesn't count as missed, but stays if it was checked off.
- Each day is recorded once (`chore_history_through` in settings), so later edits don't change the past. A rotating chore created or edited after the day being recorded is left out: the rotation restarts on edit, so who was due is no longer known.
- Skipped nights are caught up on the next run. Days before yesterday without any checks are left out (the Pi was probably off).
- `chore_history_start` in settings is the first day with complete data. Earlier rows are completed chores only.
- **Stats page** (`/admin/stats`, added 2026-12-27): `models.chore_stats` gives each current member's streak and monthly success. Only days from `chore_history_start` to yesterday count, except that today adds to a streak once all its chores are done. Percentages are chores done out of assigned, rounded down. Days without chores neither add to a streak nor end it. Opening the page runs `record_chore_history` first, so yesterday's missed chores count before 3:00 am and on a dev machine.
- **Stats on the display** (added 2026-12-27, off by default): a switch on the Stats page (`display_chore_stats` in settings) adds `chore_stats` to `/api/display`: streak and last-14-days percentage per member, longest streak first. While it's on, a switch per member below it (`members.stats_on_display`, on by default) picks who is included; this only affects the display. They're drawn at the bottom of the photo area. A streak bar moves in 30 steps, then stays at the right edge. With no photos they're always up. Otherwise they replace the photo at the first photo change at least 30 min after they last came up (every 7 min: at 35 min), for one photo interval limited to 2–5 min; the photo timer restarts after that, so photos still show when the interval is over 30 min. Dev only: `?photo_seconds=5&stats_seconds=20` speeds it up, without the 2–5 min limit.

### 5. Auth
- On first run, `/admin` asks for a PIN to be set. It is stored as a hash (werkzeug).
- All admin routes require a session that has entered the PIN. `/display` and `/api/display` stay open.
- **Admin on phones** (2026-12-08): one `@media (max-width: 640px)` block at the end of `admin.css`.
  - The menu collapses behind a ☰ button (`.menu-toggle`, shown only on phones). It drops down as a full-width list over the page, and the top bar stays pinned while scrolling. A small script in `base.html` toggles `.menu-open` on the top bar, and the button turns into ✕ while open. The current page is highlighted on every screen size.
  - Smaller page and card padding.
  - In lists, actions drop below an item's details when they don't fit. Calendars and albums (three actions each, class `stack-actions`) always put them on their own line.
  - Long links break instead of overflowing, and the ▲▼ buttons are 2.5rem.
  - Checked at 390 px wide (iPhone) on every admin page. Headless Chrome can't make a window under about 500 px, so screenshots need a 390 px iframe.

### 6. Pi deployment (`deploy/`) ✓
- Target: **Raspberry Pi OS (64-bit) with desktop**, Bookworm or later, on a monitor. Step-by-step guide: **`deploy/PI-SETUP.md`** (what you need, Imager settings, fork, clone, install, everyday commands, troubleshooting).
- Hostname and username are whatever is chosen in Imager (suggested hostname `familycal`). The scripts detect both, so nothing in the code depends on them.
- **`install.sh`** is run once as the normal user from the cloned repo and is safe to re-run. It:
  - installs packages (`python3-venv`, `sqlite3`, `curl`, `wlr-randr`, `wlopm` if available, Chromium if missing) and creates `.venv` from `requirements.txt`,
  - creates `~/family-calendar-data/` and `settings.toml`,
  - installs `/etc/systemd/system/family-calendar.service` from the template (user and path filled in),
  - turns on desktop auto-login and turns off blanking (`raspi-config nonint do_boot_behaviour B4`, `do_blanking 1`),
  - adds the kiosk autostart entry, enables the screen timer and `loginctl enable-linger`,
  - checks `/healthz` and prints the admin URL.
- **`family-calendar.service`:** gunicorn on `0.0.0.0:5000` with **one worker, 8 threads** (the background jobs must run once), `Restart=always`.
- **Kiosk (`kiosk.sh`):** started from `~/.config/autostart/family-calendar-kiosk.desktop`, which works on both the Wayland (labwc) and X11 desktops. It waits for `/healthz` and clears Chromium's "restore pages" flags after power cuts. It then runs Chromium `--kiosk` with its own profile, restarting it if it exits. Before each start it runs `screen.sh hold` (wake the screen, pause the schedule) and 30 s later `screen.sh release`: Chromium started while the monitor is asleep opens in a normal window, not full screen (seen on the real Pi after a night-time reboot, 2026-12-01).
- **Screen off 11:00 pm to 6:30 am:** a systemd **user timer runs `screen.sh auto` every minute**.
  - It asks `python -m app.screen` whether the screen should be on, using `screen_off` / `screen_on` from `settings.toml` and the vacations in the database, so changes apply within a minute.
  - **Photos pause while the screen is off** (added 2026-12-20): `/api/display` sends `screen_on` (same rule, at the app's time), and `display.js` doesn't advance the slideshow while it's false, so nothing is downloaded; it shows a new photo as soon as the screen is due on again. The hourly album check (`scheduler.refresh_photos`) is skipped too. A screen turned on by hand at night (`screen.sh on`) doesn't restart the slideshow, because the app only knows the schedule.
  - It acts only when the schedule's answer changes. The monitor is put to sleep with `wlopm` (DPMS), falling back to `wlr-randr --off` on Wayland or `xset dpms` on X11. The kiosk keeps running.
  - `screen.sh on|off` overrides by hand until the next scheduled change.
  - Booting during the night: the screen stays on until Chromium is up (about 30 s after the app answers), then goes dark within a minute.
  - **Pi lights (added 2026-12-03, not yet tried on the Pi):** the red power and green activity lights are the opposite of the screen. They're off while the display shows and on (normal triggers) at boot until the kiosk wakes the screen, and while the screen sleeps at night. `screen.sh` calls `sudo -n /usr/local/sbin/family-calendar-leds on|off` whenever it switches the screen.
    - That helper is a root-owned copy of `deploy/leds.sh`, installed by `install.sh` and allowed in the sudoers drop-in. A root copy, so editing the repo can't widen what runs as root; changes to it need `install.sh` re-run.
    - It writes `none` to `/sys/class/leds/{PWR,ACT}/trigger`, saves the original triggers in `/run` and restores them for "on".
    - Trade-off: no blinking red under-voltage warning while the display shows; use `vcgencmd get_throttled`.
  - **Monitor hotplug blips:** the ViewSonic (and many HDMI monitors) looks briefly unplugged when it sleeps, so labwc re-enabled it within seconds. `install.sh` adds `vc4.force_hotplug=<port>` to `/boot/firmware/cmdline.txt` (port 1 = HDMI 0, or 2 if the monitor is on HDMI 1), keeping `cmdline.txt.bak`. Confirmed on the real Pi 2026-12-01: stays dark overnight. Catch: this pins the display to that port. On 2026-12-02 the Pi was remounted with the cable in HDMI 1, and Chromium opened on the phantom HDMI 0 screen, so the monitor showed only the desktop. The fix is to use HDMI 0 (documented in PI-SETUP.md).
- Other devices on the network reach the admin page at `http://<hostname>.local:5000/admin`.
- Each family **forks** the GitHub repo and the Pi clones its fork over HTTPS. The auto-update (section 7) pulls from that same fork, so the family decides when changes arrive (GitHub's "Sync fork"). A private fork needs a read-only **deploy key** (`~/.ssh/family-calendar-deploy`, SSH host alias `github-family-calendar`); PI-SETUP.md covers both.

### 7. Updates & maintenance
**Two kinds of change:**
- **Content** (members, calendars, chores): edited on the admin page from any device on the network and live within about 60 s. Nothing on the Pi to touch.
- **Code and settings**: delivered over WiFi as described below.

**Setup (one time):**
- In Raspberry Pi Imager, set the hostname (`familycal`), WiFi, a user account, and turn on **SSH**. After that, `ssh <user>@familycal.local` works from the Mac.
- The code comes from the family's **fork** on GitHub, cloned over HTTPS (no password needed for a public fork; a private fork uses a read-only deploy key).

**Settings outside the code:** `~/family-calendar-data/settings.toml` holds the layout split, number of calendar weeks, screen hours, weather units and color threshold. (The weather location is set on the admin page instead.) git doesn't track it, so updates never overwrite it. Changing it means editing it over SSH, then `sudo systemctl restart family-calendar`. `config.py` falls back to built-in defaults for any missing key.

**Auto-update (`update.sh`, run nightly at 3:00 am by a systemd user timer while the screen is off):** ✓
0. Record yesterday's missed chores (`record_chores.py`, see 4c). First, so it doesn't depend on there being an update or internet. A failure is logged and the update continues.
1. `git fetch`. If there are no new commits on `main`, stop. If the new commit is the one recorded in `update-skip` (it failed before), stop.
2. Take a `pre-update` database backup and note the schema version. Fast-forward only (`git merge --ff-only`); if the Pi's copy has local changes, stop and log it.
3. Run `pip install -r requirements.txt` if that file changed.
4. Restart `family-calendar.service`.
5. **Health check:** poll `http://localhost:5000/healthz` for up to 60 s.
6. If the check fails, **roll back**: `git reset --hard <previous commit>`, reinstall the requirements if needed, put back the pre-update database if the schema version changed, restart, and record the commit in `update-skip` so it isn't retried every night.
7. Every run appends one line to `~/family-calendar-data/update.log` (trimmed to 500 lines past 1000). The admin home page shows the running version (commit, date, message, read from git at startup by `app/version.py`) and the last log line.
- The kiosk page notices the new version from `/api/display` and reloads itself.
- Push to `main` only when a change is ready. Work in progress stays on other branches.
- `update.sh` can also be run by hand over SSH to apply a change right away.

**Schema changes:** `db.py` keeps a `schema_version` and runs numbered migrations on startup, so updates that add tables or columns upgrade the existing DB in place.

**Backups:** ✓ each night at 2:30 am a timer runs `backup.sh` (`sqlite3 app.db ".backup ..."` plus a `quick_check`) into `~/family-calendar-data/backups/`, keeping the last 14 nightly and 5 pre-update copies. Restoring is described in `PI-SETUP.md`. Optionally, copy them off the Pi later (e.g. to the Mac or a NAS).

**OS updates:** manual only, no `unattended-upgrades`. Every month or two (or when needed), over SSH: `sudo apt update && sudo apt full-upgrade`, then `sudo reboot`, done when someone can check the screen afterwards. Described in `PI-SETUP.md`.

### 8. Local development (Mac)
The display is an ordinary web page, so everything except the Pi-specific bits (kiosk launch, screen timers, auto-update) runs and gets tested on the Mac.

**Running it:**
- `./scripts/dev.sh` creates/uses `.venv`, sets `FAMCAL_DATA_DIR=./dev-data` and `FAMCAL_DEV=1`, and runs `flask run --debug --host 0.0.0.0` (auto-reload on code changes).
- Display at `http://localhost:5050/display`, admin at `http://localhost:5050/admin`. Port 5050 because macOS AirPlay Receiver uses 5000; set `PORT=` to change it. The Pi still uses 5000. Phones on the same WiFi can use the Mac's `.local` name to test the admin page from mobile.
- `dev-data/` is git-ignored and fully separate from the Pi's data. Delete it to start fresh.

**Dev-only display options** (ignored unless `FAMCAL_DEV=1`, so they're never active on the Pi):
| Query param | Effect |
|---|---|
| `?frame=1920x1080` | Draws the display at that exact size, scaled to fit the browser window. Matches the Pi monitor without resizing the window |
| `?date=2026-12-07` | Pretends today is that date, for checking chore rotation, specific-date chores and the month grid |
| `?time=22:59` | Pretends it's that time, for checking midnight rollover and the clock |
| `?refresh=5` | Polls every 5 s instead of 60 s |

The same overrides work on `/api/display`, and the rotation tests use the same "today" logic, so tests and the browser agree.

**Sample data:** `.venv/bin/python scripts/seed_dev.py` (add `--reset` to start over) adds 4 members with distinct colors, a mix of rotating and specific-date chores, a member calendar and a shared calendar. The calendars point at dev-only generated feeds (`/dev/sample/<name>.ics`). These are placed relative to the current month so they never go stale, and they include overlapping trips, bars crossing a week boundary, an overnight event and a crowded day. Weather isn't seeded: set a location on the admin Weather page. Tests use the saved responses in `tests/fixtures/open-meteo*.json`.

**Kiosk look on the Mac (optional):** `open -na "Google Chrome" --args --kiosk --user-data-dir=/tmp/famcal-kiosk http://localhost:5050/display`. Quit with ⌘Q.

**What the Mac can't show:** Pi performance (rendering speed, memory with many events), the real monitor's brightness and viewing distance, and the kiosk and screen-off scripts. Those get checked on the Pi before pushing to `main`.

### 9. Going public (planned 2026-12-14; not started)
Goal: a public GitHub repo that another family can fork and set up from the docs alone, with nothing personal in its files or history.

**Already true (checked 2026-12-14):** all family data (members, calendar links, albums, weather location, PIN, secret key) lives in `~/family-calendar-data/` on the Pi, never in the repo. `settings.toml` is generated there. The scripts detect the user, home folder, hostname and HDMI port. `update.sh` pulls from whatever `origin` is, so a fork updates from itself. No secrets were ever committed (all 26 commits checked).

**What's personal in the repo now:**
- Commit author on all 26 commits: real name and Gmail address. This is the main issue.
- Kids' first names in this plan (the birthday banner examples in section 4), in current files and history.
- The GitHub username and the deploy-key setup in this plan (section 6). Harmless, but written for a private repo.
- Not an issue: the iCloud album tokens in `tests/test_photos.py` are made up; the test calendar URLs are fake; the weather fixtures are Chicago and a "Springfield" search.

**Decisions for the owner:**
1. **History:** (a) start a new public repo from a single commit and keep this one private as the archive (recommended: simplest, nothing old can leak), or (b) rewrite this repo's history with `git filter-repo --mailmap` to the GitHub no-reply address and scrub the names, then force-push. Either way, every commit gets a new ID.
2. **License:** none yet, which means others may look at it but not legally use it. MIT is the usual choice for "use it however you like".
3. **Your own Pi:** after the switch it should pull from the public repo (or keep pulling from the private one and never be public-facing itself).

**Steps (one at a time):**
1. ✓ **Docs for other families (2026-12-14):** README "Set one up for your family"; `deploy/PI-SETUP.md` gains "What you need", a fork step (private-fork deploy key now optional), clone over HTTPS, and a step 6 for `settings.toml`; new `docs/ADMIN-GUIDE.md` walks through every admin page, including where to find ICS links (Google, iCloud, Outlook, team apps) and album links.
2. ✓ **Scrub files (2026-12-14):** birthday examples in section 4 now use placeholder names; sections 6 and 7 and the Decisions table describe a fork instead of the private repo; PI-SETUP.md no longer has the "Pis set up before the auto-update existed" note.
3. ✓ **`LICENSE` (2026-12-14):** MIT, copyright "doubldragon" (the GitHub username, so no real name in the repo); README has a License section.
4. **Commit identity:** `git config --global user.email <id>+<username>@users.noreply.github.com` and turn on GitHub → Settings → Emails → "Keep my email addresses private" and "Block command line pushes that expose my email".
5. **History** (per decision 1):
   - (a) `git checkout --orphan public && git add -A && git commit` → push to a new empty public repo as `main`.
   - (b) `git filter-repo --mailmap <file> --replace-text <names file>` on a fresh clone, check with `git log --all -p | grep`, force-push.
   - Before pushing, re-run the audit greps (email, names, `sharedalbum/#`, `published/`, IPs) over `git log --all -p`.
6. **Repoint this Pi** (both options change every commit ID, so `update.sh`'s fast-forward-only merge would refuse): over SSH, `cd ~/family-calendar && git remote set-url origin https://github.com/<user>/family-calendar.git && git fetch && git reset --hard origin/main && sudo systemctl restart family-calendar`. The database and settings are untouched. The deploy key can then be removed from GitHub and `~/.ssh/config`.
7. **GitHub settings:** make public; protect `main` (no force-push) once history is final; add a description and topics (raspberry-pi, family-calendar, kiosk).
8. **Try it as a stranger:** follow README → PI-SETUP → ADMIN-GUIDE from a fork on a spare SD card (or at least read through them cold) and fix whatever's unclear.

**Consequence to keep in mind:** anyone who clones the original instead of forking gets its `main` installed nightly. The docs steer people to fork; keep `main` deployable (the health-check rollback still protects them).

## Build order
1. Flask skeleton, DB schema, settings, PIN auth, `FAMCAL_DATA_DIR`, `scripts/dev.sh`
2. Members CRUD and the color-distance check (plus unit tests for `colors.py`)
3. Chores CRUD and the rotation logic (plus unit tests for `chores.py`)
4. Calendars CRUD, ICS fetch and recurring-event expansion, background refresh
5. Display page: layout, month grid, chore bars, polling, dev options (`frame`, `date`, `time`, `refresh`), `seed_dev.py`
6. Weather widget (Open-Meteo)
6b. Photo slideshow (iCloud / Google shared albums) ✓
6c. Light display, today's date header, seasonal / holiday themes with admin Theme page ✓
7. Deploy scripts (service, kiosk, screen on/off timers, `settings.toml`) and testing on a real Pi: scripts ✓, real-Pi test pending
8. Auto-update (`update.sh`, `/healthz`, rollback, timer), DB migrations, nightly backups, version on the admin page ✓ (tested locally against a fake remote; real-Pi run pending)

## Verification
- `pytest`: color distance (near-identical colors rejected, distinct ones allowed); cyclical rotation (Monday-only advances weekly, multi-weekday advances per occurrence, wraps around, re-anchor keeps order); non-cyclical chores show on their dates and as upcoming; checking chores off (shared chores, order, only today, member PINs), the nightly chore history (missed chores, edits, deletions, skipped nights), the QR code and where it goes; ICS expansion of a sample recurring `.ics` file; weather parsing with a mocked Open-Meteo response; album links, iCloud (redirect, video skip, size choice) and Google page parsing with fake responses, sync add/remove/keep-on-error, on-demand fetch, cache pruning and the outage fallback.
- Photos with real albums: iCloud confirmed with a real 154-photo album (2026-11-30), and an iOS 27 `photos.icloud.com/shared/album/` link with an 18-photo album (2026-11-30). Google Photos still to try with a real album.
- Screen schedule: run `screen-off.sh` / `screen-on.sh` by hand on the Pi, then check `systemctl --user list-timers`.
- Locally: run `./scripts/dev.sh` and `seed_dev.py`. Open `/display?frame=1920x1080` and step through `?date=` values to check rotation and the month grid. Confirm the dev options do nothing without `FAMCAL_DEV=1`.
- Run the dev server locally, add members, calendars and chores from a second device on the LAN, and confirm `/display` updates within 60 s.
- Chores page: scan the QR code on the kitchen display with a phone, check off a chore, and confirm the display follows within about 10 s.
- Auto-update: push a trivial change and run `update.sh` by hand to confirm it updates. Push a deliberately broken change and confirm it rolls back and logs the failure. Check that the timer appears in `systemctl list-timers`.
- On the Pi: reboot and confirm it boots into the kiosk display with no manual steps and that the admin page is reachable from another computer.

## Open questions / future ideas
- **Correcting past chores** on the admin Stats page, since phones can only change today.
- Admin UI for `settings.toml` (layout split, screen hours, weather units), if needed later.
- More weather (hourly or a multi-day forecast), maybe later.
- Copy backups off the Pi automatically?
- **Cast video from a phone (AirPlay receiver).** Run [UxPlay](https://github.com/FDH2/UxPlay) (open source) as a service so the Pi shows up in the iPhone's AirPlay / Screen Mirroring list (e.g. "Kitchen"). Casting opens a full-screen video window over the calendar; stopping closes it, and the kiosk underneath is untouched. Notes from 2026-12-01:
  - Pi 4 hardware-decodes 1080p H.264. Test the full-screen window on the labwc desktop.
  - Sound goes out over HDMI, but the VA2456 probably has no speakers: add speakers on the monitor's audio out, or a USB / Bluetooth speaker.
  - DRM apps (Netflix, Disney+) usually refuse non-Apple receivers. Photos, home videos, YouTube and mirroring should work.
  - Wake the screen when casting starts during the off hours, and re-apply the schedule when it ends (hook into `screen.sh`).
  - Optional on-screen PIN so only people in the room can cast. On/off setting on the admin page.
  - Android (Chromecast) receivers on Linux are patchy: a maybe.
