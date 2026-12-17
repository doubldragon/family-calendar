# Setting up the Raspberry Pi

From a blank SD card to the display on the wall. It takes about 30 minutes, mostly waiting.
The commands below assume the hostname `familycal`. If you pick another one, use it wherever
`familycal` appears.

## What you need

- A **Raspberry Pi 4** (2 GB or more) with its power supply. It's been run on a Pi 4; a Pi 5 should
  work the same but hasn't been tried.
- A **microSD card**, 16 GB or larger.
- A **monitor** and a **micro-HDMI to HDMI** cable. A TV works too.
- **WiFi** (or an Ethernet cable) and a **GitHub account**.
- A Mac or PC on the same network, to set things up from.

Once it's running, everything else (people, calendars, chores, photos) is added from a phone or
computer, as described in [the admin guide](../docs/ADMIN-GUIDE.md).

## 1. Write the SD card (on the Mac)

1. Install and open **Raspberry Pi Imager**.
2. Choose your Pi model, then **Raspberry Pi OS (64-bit)**: the normal one *with desktop*, not Lite.
3. When it asks to customise the settings, choose **Edit settings**:
   - **Hostname:** `familycal`
   - **Username and password:** anything you like. This is the Pi's own login (separate from the admin PIN).
   - **Wireless LAN:** your WiFi name and password, and your country.
   - **Locale:** your **time zone**. This matters: calendar times, chores and the screen schedule all use the Pi's clock.
   - **Services tab:** turn on **SSH** (password authentication is fine).
4. Write the card, put it in the Pi, connect the monitor, and power it on. The first boot takes a few minutes.

## 2. Connect from the Mac

```bash
ssh <your-username>@familycal.local
```

If `familycal.local` isn't found, wait a minute and try again, or use the Pi's IP address from your router.

## 3. Make your own copy (fork) on GitHub

On GitHub, open this repo and press **Fork**. Your Pi installs from your fork and updates
itself from it every night, so **you decide when new changes arrive**: nothing reaches your
wall until it's in your fork. To take new changes later, open your fork and press **Sync fork**,
and the Pi picks them up that night.

(You could clone the original repo directly instead, but then your Pi would install whatever
is pushed to it, automatically, every night.)

Your fork is public, like the original. That's fine: your family's details never go in the
repo. They're stored only on the Pi.

**If you made your fork private,** the Pi needs a key to read it. Do the next part; otherwise
skip to step 4.

### Only for a private fork: a deploy key

A **deploy key** is an SSH key that can only read this one repo. Run these on the Pi:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/family-calendar-deploy -N "" -C "familycal deploy key"
cat >> ~/.ssh/config <<'EOF'
Host github-family-calendar
  HostName github.com
  User git
  IdentityFile ~/.ssh/family-calendar-deploy
  IdentitiesOnly yes
EOF
cat ~/.ssh/family-calendar-deploy.pub
```

Copy the line that `cat` prints (it starts with `ssh-ed25519`). On GitHub, open the repo, then
**Settings → Deploy keys → Add deploy key**. Paste the line, call it "familycal", and leave
**Allow write access** unticked. In step 4, clone with
`git clone github-family-calendar:<your-github-username>/family-calendar.git ~/family-calendar`
instead, and answer `yes` if SSH asks whether to trust github.com.

## 4. Download and install

On the Pi, with your GitHub username in place of `<your-github-username>`:

```bash
git clone https://github.com/<your-github-username>/family-calendar.git ~/family-calendar
~/family-calendar/deploy/install.sh
```

The installer asks for your password once (sudo). It then:

- installs the system packages and the app's Python packages,
- creates `~/family-calendar-data/` (database, `settings.toml`, photos),
- starts the app as a service that restarts on failure and on every boot,
- turns on desktop auto-login, turns off screen blanking, and opens the display full screen at login,
- tells the Pi to treat the HDMI port as always connected (`vc4.force_hotplug` in
  `/boot/firmware/cmdline.txt`; a backup is kept as `cmdline.txt.bak`). Without it, many
  monitors wake themselves seconds after being put to sleep. **This ties the display to the
  port the monitor is in when the installer runs.** Use HDMI 0, the micro-HDMI port next to
  the USB-C power port, and keep it there,
- adds a timer that turns the monitor off and on at the `screen_off` / `screen_on` times,
- turns the Pi's red and green lights off while the display is showing. They're on as normal
  during boot (so you can see it powering up) and while the screen is off at night,
- adds nightly timers: a database backup at 2:30 am and an update from GitHub at 3:00 am.

It's safe to run again at any time.

## 5. Reboot and finish setup

```bash
sudo reboot
```

The Pi should come up straight into the display. Then, from any computer at home, open
**http://familycal.local:5000/admin**, choose the admin PIN, and add members, calendars, chores,
weather and photos. [The admin guide](../docs/ADMIN-GUIDE.md) walks through each page.

**Reserve the Pi's IP address** in your router's settings (often called a DHCP reservation). The
QR code for checking off chores points to that address. The code updates itself if the address
changes, but bookmarks on people's phones don't.

## 6. Optional: change the defaults

`~/family-calendar-data/settings.toml` holds a few settings that aren't on the admin pages:
the screen's off and on times (11 pm to 6:30 am to start), how many weeks the calendar shows,
how wide the calendar is, °F or °C, and how often calendars refresh. Each one is explained in
the file. Edit it with `nano ~/family-calendar-data/settings.toml`, then
`sudo systemctl restart family-calendar`. Updates never overwrite it.

## Updates

**The app updates itself.** Every night at 3:00 am (while the screen is off) the Pi checks
the GitHub repo it was cloned from (your fork) for new commits on `main`. If there are any it
backs up the database, pulls them,
installs any new Python packages and restarts the app. The display reloads itself.

If the app doesn't come back up within a minute, the update is **rolled back** to the previous
version (and the database backup put back, if the new code had changed it), and that commit
isn't tried again. Push a fix and the next night picks it up.

The admin home page shows the running version and the result of the last update check.
The full history is in `~/family-calendar-data/update.log`.

**To update right away** instead of waiting for the night (same checks and rollback):

```bash
~/family-calendar/deploy/update.sh
```

**Raspberry Pi OS updates are manual.** Every month or two, at a time you can check the screen
afterwards:

```bash
sudo apt update && sudo apt full-upgrade
sudo reboot
```

## Backups

Each night at 2:30 am the database (members, chores, calendars, settings made on the admin
pages) is copied to `~/family-calendar-data/backups/`. The newest 14 nightly copies are kept,
plus the newest 5 taken just before updates. `settings.toml` isn't in them; it rarely changes.

To restore one:

```bash
sudo systemctl stop family-calendar
ls ~/family-calendar-data/backups/                      # pick one
cp ~/family-calendar-data/backups/app-<date>-nightly.db ~/family-calendar-data/app.db
rm -f ~/family-calendar-data/app.db-wal ~/family-calendar-data/app.db-shm
sudo systemctl start family-calendar
```

To keep copies off the Pi, copy the folder to the Mac now and then:
`scp -r <your-username>@familycal.local:family-calendar-data/backups ~/Desktop/`

## Everyday commands (over SSH)

| What | Command |
|---|---|
| App status | `systemctl status family-calendar` |
| App log (live) | `journalctl -u family-calendar -f` |
| Restart the app (e.g. after editing settings) | `sudo systemctl restart family-calendar` |
| Edit settings | `nano ~/family-calendar-data/settings.toml` |
| Screen on / off now | `~/family-calendar/deploy/screen.sh on` (or `off`) |
| Screen schedule log | `journalctl --user -u family-calendar-screen -n 20` |
| Update now | `~/family-calendar/deploy/update.sh` |
| Update history | `tail ~/family-calendar-data/update.log` |
| Back up now | `~/family-calendar/deploy/backup.sh` |
| When the timers run next | `systemctl --user list-timers` |

The screen times in `settings.toml` take effect within a minute; no restart is needed for those.
Turning the screen on by hand at night lasts until the next scheduled change (6:30 am).

## Troubleshooting

- **Desktop shows but the calendar never appears (e.g. after moving the Pi):** the monitor is
  probably in the other HDMI port. The Pi is told a monitor is always on the port chosen at
  install, so Chromium opens full screen there, on a screen that isn't connected. Move the
  cable to HDMI 0 (next to the USB-C power port) and reboot. To use HDMI 1 for good instead,
  change `vc4.force_hotplug=1` to `=2` in `/boot/firmware/cmdline.txt` and reboot.
- **Black screen with a mouse pointer, or the desktop instead of the display:** check that the
  app is running (`systemctl status family-calendar`). The kiosk waits up to 3 minutes for it
  after boot. Then check `ls ~/.config/autostart/`.
- **Admin page not reachable from the Mac:** try the Pi's IP address,
  `http://<ip>:5000/admin`. `hostname -I` on the Pi shows it.
- **The chores QR code doesn't open:** the phone must be on your home Wi-Fi, not mobile data or a
  guest network. If there's no QR code on the calendar, the Pi has no network connection.
- **An update didn't arrive:** read the end of `~/family-calendar-data/update.log`. "Local
  changes" means a file in `~/family-calendar` was edited on the Pi; `git status` there shows
  which, and `git checkout -- <file>` undoes it.
- **Screen doesn't turn off at night:** run `~/family-calendar/deploy/screen.sh off` while
  logged in over SSH and read the message it prints.
  - **It goes dark, then comes back a few seconds later:** the monitor looks briefly
    unplugged when it sleeps. Check that `/boot/firmware/cmdline.txt` ends with
    `vc4.force_hotplug=1` (re-running `install.sh` adds it), then reboot.
    `timeout 30 udevadm monitor --kernel --subsystem-match=drm` shows the blips as
    `change ... card1` lines.
- **The display is in a normal window, not full screen:** Chromium opened while the monitor
  was asleep. `pkill -f "family-calendar/chromium"` restarts it full screen within seconds.
  (The kiosk now wakes the screen before starting Chromium, so this shouldn't recur.)
- **The Pi's lights stay on while the display is showing:** re-run `install.sh` (it installs
  `/usr/local/sbin/family-calendar-leds`), then `~/family-calendar/deploy/screen.sh on`.
  `sudo /usr/local/sbin/family-calendar-leds on` brings them back by hand.
  Lights still on after the calendar has been up a minute mean the screen script didn't run.
  With the screen showing and the lights off, a power problem won't show as a blinking red
  light: `vcgencmd get_throttled` should print `throttled=0x0`.
- **Emoji (the birthday 🎂) show as boxes:** `fc-list | grep -i emoji` should list Noto Color
  Emoji; if not, `sudo apt install fonts-noto-color-emoji`. Then run `fc-cache -f` and
  `pkill -f "family-calendar/chromium"`. Chromium only notices new fonts when it starts.
- **The Pi doesn't boot after `cmdline.txt` was changed:** put the SD card in the Mac, open the
  `bootfs` drive and copy `cmdline.txt.bak` over `cmdline.txt`.
