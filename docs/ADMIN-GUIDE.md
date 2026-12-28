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
- **Picture** (optional): set one under **Edit**, or each person can choose their own on the chores
  page. It replaces their initial in the circles on the display and the chores page, with a ring in
  their color. On a chore that's theirs alone, the ring is black or white so it stands out. After choosing a photo, drag it and
  zoom to fit it in the circle. To adjust it later, choose the photo again. JPEG, PNG or WebP, up to 20 MB.
- **PIN:** each person has their own PIN for checking off chores on their phone. They
  choose it the first time, or you can set it under **Edit**. If they forget it, set a new one or
  remove it so they can choose again. Either way they're signed out on their phone.
- **Admin:** a switch under **Edit**, for members who have a PIN. Their own PIN
  then gives them the admin view. On the chores page that's everyone's chores and stats, and
  checking off chores for anyone. Make sure they're the one who
  knows that PIN. Removing the PIN turns this off. These settings pages still need the admin PIN.
- **Shared color:** set at the bottom of the page. It's used for everything that isn't one
  person's: events from shared calendars, chores with more than one person, and vacations. It
  must stand apart from the members' colors too. Until you choose one, it's gray.

## 3. Calendars

Each calendar is a link to an **ICS feed**: a web address that calendar apps publish for
reading. Give it a name and choose whose it is. Events take that person's color. Choose
**Shared** for a family calendar: its events use the shared color from the Members page.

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

### Vacations

Add a vacation at the bottom of the Calendars page: a name, the first day and the last day. It
shows on the calendar like an event, in the shared color. While you're away:

- **The screen stays off**, from noon on the first day until noon on the last day. The first
  morning and the last afternoon are ordinary days, and the screen still goes off at night.
- **Chores are paused** on every day from the first to the last. Rotating chores pick up after
  the vacation with whoever was next before it. Specific-date chores on those days are hidden
  (they stay on the Chores page, so you can move them), and nothing counts as missed.

Days that have passed can't change, because that would change whose turn it is now. So a
vacation can't start before today, and once it has started you can make it longer or shorter
but not move its first day or delete it. **End today** finishes it early: the screen comes on at
noon and chores start again tomorrow.

## 4. Chores

Today's chores appear in the right-hand column, each in the color of the person doing it. A
chore shared by several people uses the shared color, with a circle for each person.
Two kinds:

- **Rotating:** choose the people in turn order and the days it happens (e.g. Mon, Wed, Fri).
  Each time it comes round, it moves to the next person. **Next up** sets who goes first.
- **Specific dates:** one-off jobs on the dates you pick. Everyone chosen is shown.
  They also appear under **Upcoming:** below today's chores for the 3 days before,
  grouped by day.

### Checking off chores

Scan the **QR code** on the calendar with a phone on your home Wi-Fi, or open `/chores` at the
same address as the admin page, e.g. `http://192.168.1.50:5000/chores`. Bookmark it or add it to
the phone's home screen to skip the scan next time.

The first time, tap your name and enter your PIN, or create one if you don't have one yet. The
phone remembers you after that. **Switch** at the top signs in someone else.

- **Today's Chores:** your own chores. Tap one to check it off, and tap again to undo. On a shared
  chore, everyone checks off their own part.
- **Tomorrow's Chores:** a preview. These can't be checked off ahead of time.
- **Your Stats:** your streak, and how many of your chores you've done in the last 2 weeks and this
  month.
- **Your Picture:** choose a photo to show instead of your initial. Drag it and zoom (or pinch) to fit
  it in the circle. **Remove** goes back to your initial.

A member set as an admin sees everyone's chores and stats, their own first, and can check off chores
for anyone.

**Admin**, below the names, does the same with the admin PIN. It shows everyone's chores and stats, and can check
off chores for anyone, such as a child without a phone. It asks for the PIN again after 30 days.

The calendar follows within about 10 seconds. A finished chore is crossed out, changes
from a solid bar to an outline, and moves to the bottom of Today's Chores. On a shared chore,
each person's circle moves to the right and looks pressed in when they're done. The chore is
finished once everyone is.

Until someone has a PIN, anyone on your home network can choose one for them. If that happens,
remove it on their Edit page.

Each night the Pi also saves which of the day's chores weren't checked off. This history is kept
even if you delete the chore or the person.

### Stats

The **Stats** page shows how everyone is doing:

- **Current streaks:** days in a row with every chore done. Days without chores, including
  vacations, don't add to a streak or end it. Today counts once all of today's chores are done.
- **Monthly success:** the share of each person's chores that were checked off, for up to the last
  6 months. Today isn't included until it's over.

Turn on **Show chore stats on the display** at the top of the page to put them in the photo area,
at the bottom right of the calendar:

- **Streaks:** a bar per person, longest first, with the number of days on the left. The bar
  reaches the right edge at 30 days and stays there while the number keeps counting.
- **Last 2 weeks:** each person's completion percentage for the 14 days up to yesterday.

Under **Who to show**, switch off anyone who shouldn't be on the display. Everyone starts switched on,
and your choices are kept while the main switch is off. People who are switched off still have their
history saved, and still appear on the rest of the Stats page and on the chores page.

With no photos the stats are always shown. With photos, they take over at the first photo change
at least 30 minutes after they last appeared. They stay for as long as a photo does, but at least
2 minutes and at most 5, and then the next photo follows.

Only today's chores can be checked off, so one that was done but not checked counts as missed.

The QR code sits in the last day on the calendar that has no events, so it moves around. It only
works on your home network, because it points to the Pi's IP address.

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
changes. The slideshow pauses while the screen is off, at night and on vacation, so no photos are
downloaded then.

## 7. Theme (optional)

The display's colors follow the seasons and holidays. The Theme page shows each month's look and
lets you change it.
