# Filling in the display

Once the Pi is set up ([deploy/PI-SETUP.md](../deploy/PI-SETUP.md)), everything on the display
is added from the admin page. Open it on any phone or computer on your home network:

**http://familycal.local:5000/admin** (use your Pi's hostname if it isn't `familycal`)

If that address doesn't load, use the Pi's IP address instead, e.g. `http://192.168.1.50:5000/admin`.
Your router's app lists it, or run `hostname -I` on the Pi. It helps to reserve that address for
the Pi in your router's settings, so it never changes.

Changes show on the display within a minute. Nothing needs restarting.

Work through the pages in this order: people first, because calendars and chores are tied to them.

## 1. Choose a PIN

The first visit asks you to choose an admin PIN. Anyone on your home network who knows it can
change the display. The display itself needs no PIN.

## 2. Members

Add each person. Every member gets a **color**, used for their calendar events and chores.

- A color that stands apart from everyone else's is filled in for you. You can change it, but
  the page won't accept two colors that are hard to tell apart.
- Text on each color is set to black or white automatically, whichever reads better.
- **Birthday** (optional): on the day, that date on the calendar turns into a banner in their
  color with a 🎂 and their name. The year isn't shown.

## 3. Calendars

Each calendar is a link to an **ICS feed**: a web address that calendar apps publish for
reading. Give it a name and choose whose it is. Events take that person's color. Choose
**Shared** for a family calendar and give it a color of its own.

Where to find the link:

- **Google Calendar** (on a computer): Settings → click the calendar under "Settings for my
  calendars" → Integrate calendar → copy **Secret address in iCal format**.
- **iCloud**: in the Calendar app, open the calendar's sharing settings, turn on
  **Public Calendar** and copy the link. It starts with `webcal://`, which is fine to paste.
- **Outlook.com / Microsoft 365**: Settings → Calendar → Shared calendars → Publish a calendar
  → choose the calendar and "Can view all details" → copy the **ICS** link.
- **Sports and school apps** (TeamSnap, etc.): look for "Subscribe", "Sync" or "Export" to
  calendar, and copy the link it offers.

A few things to know:

- Anyone who has one of these links can read that calendar. They're stored only on your Pi, and
  the admin page shows just the start of each one.
- Calendars are re-read every 15 minutes. Some services cache their feed for a few hours, so
  a new event can take that long to appear.
- The Calendars page shows when each calendar was last read and any error.

## 4. Chores

Today's chores appear in the right-hand column, each in the color of the person doing it. Two
kinds:

- **Rotating:** choose the people in turn order and the days it happens (e.g. Mon, Wed, Fri).
  Each time it comes round, it moves to the next person. **Next up** sets who goes first.
- **Specific dates:** one-off jobs on the dates you pick. Everyone chosen is shown.

## 5. Weather

Search for your city or ZIP code and pick the right place. Until a location is set, the weather
is hidden. Weather comes from [Open-Meteo](https://open-meteo.com) and needs no account.
For °C instead of °F, change `weather_units` in `settings.toml` (see
[PI-SETUP.md](../deploy/PI-SETUP.md), step 6).

## 6. Photos (optional)

A slideshow from a shared photo album plays at the bottom of the chore column. With no albums
it's hidden.

- **iCloud:** in Photos, open the shared album → the people icon → turn on **Public Website**
  → copy the link. (On a Mac: the people button in the toolbar → Public Website.)
- **Google Photos:** open the album → Share → **Create link**. Only the first few hundred
  photos of a very large album come through.

New photos added to the album appear within the hour. You can also set how often the photo
changes.

## 7. Theme (optional)

The display's colors follow the seasons and holidays. The Theme page shows each month's look and
lets you change it.
