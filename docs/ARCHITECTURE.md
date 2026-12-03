# Architecture

Home Board is one Python web app (FastAPI) plus a few small services on a Raspberry Pi 4B. The Pi drives a 1024x600 touchscreen in kiosk mode. Phones open the same app under `/admin`. To set up a Pi from a blank SD card, follow the [Pi setup guide](../deploy/PI_SETUP.md).

## Services on the Pi

The code is checked out at `/opt/homeboard`. `deploy/install.sh` installs everything below as systemd units from `deploy/`.

| Service | Unit | What it does |
| --- | --- | --- |
| API | `homeboard-api.service` | uvicorn runs `app.main:app` on `127.0.0.1:8000` as the `homeboard` user. Serves every page, the JSON API under `/api`, photos and thumbs. |
| nginx | config in `deploy/nginx/` | Listens on port 80 (and 443 once https is set up) and proxies to the API. A second listener on `127.0.0.1:8081` is only for the tunnel; it sets `X-Homeboard-Tunnel: 1`, and `app/auth.py` then asks for the board password. |
| Tunnel | `homeboard-tunnel.service` | `cloudflared` opens an outbound Cloudflare Tunnel to nginx on 8081, for use away from home. Optional. |
| Kiosk | `homeboard-kiosk.service` | `deploy/kiosk.sh` starts `cage` (a one-window Wayland compositor) with Chromium in kiosk mode at `http://localhost/`. It shows `deploy/splash/` until the site answers. A timer restarts it every night. |
| Helper | `homeboard-helper.service` | `deploy/helper/helperd.py` on `127.0.0.1:8002`, run as the desktop user. Handles what the API user may not: Bluetooth speaker connect and disconnect, speaker volume through `wpctl`, reboot, and restarting Soloist. The API calls it from `app/routes_sound.py`. |
| Soloist | `homeboard-soloist.service` | Spotify Connect speaker ("Home Board") that plays through the Bluetooth soundbar. A weekly timer fetches new builds (`deploy/soloist-update.sh`). |
| Soloist events | `homeboard-soloist-events.service` | Pipes `soloist ctl trace` into `deploy/soloist-event.sh`, which posts track, volume and play state to the API (`/api/spotify/event`) and to the helper (`/playing`). |
| Backup | `homeboard-backup.timer` | Nightly copy of the database and photos to `/var/backups/`. |

How they talk:

```
phone --http/https--> nginx :80/:443 ----> API :8000 <---- Chromium kiosk (cage)
away  --> Cloudflare --> cloudflared --> nginx :8081 (password) --> API :8000
API  --http--> helper :8002 --> bluetoothctl, wpctl, reboot, soloist
Soloist --trace--> soloist-event.sh --> API /api/spotify/event and helper /playing
```

## Data dir

All state lives in one folder: `/var/lib/homeboard` on the Pi, `./data` on a desktop, or whatever `HOMEBOARD_DATA` says (`app/settings.py`).

- `homeboard.db`: SQLite. Schema changes are numbered files in `app/migrations/`, applied in order at start.
- `photos/` and `thumbs/`: uploaded photos and their thumbnails, served at `/photos` and `/thumbs`.
- `weather.json`: the last good forecast.
- `spotify.json`: the Spotify sign-in tokens.

Secrets are not in the data dir or the repo. The installer writes them under `/etc/homeboard/` (DNS token, tunnel token, password hash, Spotify app keys, speaker address), readable only by root, and passes them to the services as systemd credentials or env files.

## Live updates (SSE)

`GET /api/events` is a Server-Sent Events stream (`app/events.py`). When data changes, the route calls `events.publish(name)`, and every open page gets the event name and reloads what it needs. The names are:

- `photos_changed`
- `lists_changed`
- `events_changed` (calendar)
- `settings_changed`
- `spotify_changed`
- `weather_changed`

The board also counts as "online" while it holds an SSE connection from the Pi itself (`events.display_connected`).

## Pages and their scripts

Templates are in `app/templates/`, scripts and styles in `app/static/`. Routes for pages are in `app/main.py`; API routes are in `app/routes_*.py`.

| Page | URL | Template | Scripts |
| --- | --- | --- | --- |
| Board (slideshow, TV channel, Control Panel) | `/` | `display.html` | `display.js`, `player.js`, `showall.js` |
| TV screen (widgets, loaded in a frame on the board) | `/tv` | `tv_screen.html` | `tv_screen.js`, `calendar_util.js`, `player.js` |
| Start | `/admin` | `start.html` | `start.js`, `tv_admin.js`, `ui.js` |
| Photos | `/admin/photos` | `admin.html` | `admin.js`, `showall.js`, `ui.js` |
| Lists | `/admin/lists` | `lists.html` | `lists.js`, `ui.js` |
| Calendar | `/admin/calendar` | `calendar.html` | `calendar.js`, `calendar_util.js`, `ui.js` |
| Settings | `/admin/settings` | `settings.html` | `settings.js`, `settings_sound.js`, `player.js`, `showall.js`, `ui.js` |
| Sound | `/admin/sound` | `sound.html` | `sound.js`, `player.js`, `showall.js` |
| About | `/admin/about` | `about.html` | `about.js` |

Shared styles: `win95.css` (the look), `admin.css` (phone pages), `display.css` and `tv.css` (board). `player.js` is the shared Spotify player used by the board, TV screens, Settings and Sound.

Night dim runs in the API process: `app/nightdim.py` is a thread started at app start that sets the screen brightness at the night start and end times.
