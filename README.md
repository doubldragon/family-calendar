# Family Calendar

A wall display for the kitchen, run on a Raspberry Pi with a monitor. It shows:

- a calendar of the next few weeks, built from each family member's calendar feeds (ICS) and color-coded by person
- today's chores, rotating between people automatically, plus one-off chores coming up in the next few days
- the weather and a photo slideshow from a shared iCloud or Google Photos album
- birthdays

Everything is set up from an admin page that any phone or computer on the home network can open, protected by a PIN. Family members check off their chores from a phone by scanning the QR code on the calendar.

Built with Python (Flask) and SQLite, with plain HTML, CSS and JavaScript.

## Set one up for your family

1. **Fork** this repo on GitHub. Your Pi installs from your fork and updates from it nightly.
2. **Set up the Pi:** [deploy/PI-SETUP.md](deploy/PI-SETUP.md) goes from a blank SD card to
   the display on the wall in about 30 minutes, with one install script doing most of the work.
3. **Fill it in** from your phone: [docs/ADMIN-GUIDE.md](docs/ADMIN-GUIDE.md) covers members,
   calendars, chores, weather and photos.

Nothing about your family goes in the code. Names, calendar links, albums, your location and
the PIN are stored only on the Pi, in `~/family-calendar-data/`.

## Run it on a Mac

Needs [uv](https://docs.astral.sh/uv/).

```bash
./scripts/dev.sh                          # creates .venv on first run
.venv/bin/python scripts/seed_dev.py      # optional: sample members, chores and calendars
.venv/bin/python scripts/seed_dev.py --history   # optional: also add 90 days of chore history
```

- Display: http://localhost:5050/display
- Admin: http://localhost:5050/admin

Local data lives in `dev-data/`, which git ignores. Add `?date=2026-12-25&time=08:00` to the display's address to see another day.

## Tests

```bash
.venv/bin/python -m pytest
```

GitHub runs these on every pull request ([tests.yml](.github/workflows/tests.yml)).

## Layout

| Folder | What's in it |
|---|---|
| `app/` | The web app: display, admin pages, calendar, chore, weather and photo code |
| `deploy/` | Pi setup and scripts: install, nightly update and backup, kiosk browser, screen on/off |
| `docs/` | Guides for using the display |
| `scripts/` | Running and seeding locally |
| `tests/` | pytest tests |

[family-calendar-plan.md](family-calendar-plan.md) has the full design notes and decisions.

## License

MIT: use, change and share it freely. See [LICENSE](LICENSE).
