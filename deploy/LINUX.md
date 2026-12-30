# Linux deployment (web app + official CS2 server)

This path runs the Queued web app on the Linux box and the official CS2 dedicated
server on the same machine or a separate Linux host. Only the reverse proxy or
tunnel is public. The app port stays on loopback.

Files:
- `Dockerfile`, `.dockerignore`, `docker-compose.yml` - container path for the app.
- `systemd/queued.service` - user service for the app (non-Docker path, uses `%h/queued`).
- `systemd/cs2-server.service` - user service for the official CS2 server (uses `%h/cs2`).
- `systemd/cloudflared-queued.service` - user service for the Cloudflare named tunnel.
- `deploy/queued.env.example` - environment file template for `owner/queued.env`.
- `deploy/nginx/queued.conf` - nginx reverse proxy with forwarded client headers.
- `deploy/cloudflared/config.yml.example` - Cloudflare named tunnel config.
- `deploy/cs2/queued.cfg.example` - official CS2 server config template.
- `cs2-plugin/QueuedReporter/` - CounterStrikeSharp plugin source, build file and config template.
- `tests/test_cs2_plugin.py` - test for the match lookup endpoint and the `match_end` payload.

## 1. Environment file and secrets

On the host:
```
cd ~/queued
mkdir -p data
cp deploy/queued.env.example owner/queued.env
chmod 600 owner/queued.env
```
Edit `owner/queued.env`:
- `PUBLIC_BASE` must be the exact public HTTPS URL, for example `https://www.queuedcs.com`.
- `HOST=127.0.0.1`, `PORT=8798` for systemd or a host tunnel.
- Non-secret settings (`PUBLIC_BASE`, `HOST`, `PORT`, staff IDs, payment links) live here.
- Secrets (`SERVER_API_KEY`, `CS2_RCON_PASSWORD`, Steam, Stripe, mail keys) go in the
  encrypted vault `owner/secrets.cred` via `owner/write_queued_config.py`,
  `owner/set_integrations.py` or `owner/set_dathost.py` (never as plaintext in `queued.env`).
  The CS2 server sends `SERVER_API_KEY` to `POST /api/server/event`.

`owner/queued.env`, `owner/secrets.cred` (and the legacy `owner/secrets.json`) and `data/`
are already in `.gitignore`.

## 2. Run the app

### Option A: Docker Compose (recommended)

Requirements: Docker Engine and Compose v2, `owner/queued.env` present.

```
docker compose build
docker compose up -d
docker compose ps
curl -fsS http://127.0.0.1:8798/healthz
```
- The compose file binds `127.0.0.1:8798:8798` on the host only.
- `queued_data` is a named Docker volume for `/app/data`: SQLite database,
  uploads, cached icons and rate limits. It survives rebuilds and restarts.
- `./owner` is mounted read-only at `/app/owner`; secrets are not baked into the image.
- The image listens on `0.0.0.0:8798` inside the container; the host publish still stays on loopback.
- `docker compose logs -f queued` shows app logs.

Owner commands that change the database must run inside the container:
```
docker compose exec queued python owner/set_server.py --addr <public-ip>:27015 --open
docker compose exec queued python owner/add_server.py --region NA --addr <public-ip>:27015 --label "Official NA"
```
Run `owner/write_queued_config.py` and `owner/set_access_key.py` on the host
(they write into `owner/`), then `docker compose restart queued`.

Backup the volume while the app is stopped:
```
docker compose stop queued
docker run --rm -v queued_queued_data:/data -v "$PWD":/backup alpine \
  tar czf /backup/queued-data-$(date +%F).tgz -C /data .
docker compose start queued
```
Restore with the same `docker run` command and `tar xzf /backup/<file>.tgz -C /data`
while `queued` is stopped.

### Option B: systemd user service

```
cd ~/queued
python3 tools/check.py
mkdir -p data
cp systemd/queued.service ~/.config/systemd/user/queued.service
systemctl --user daemon-reload
systemctl --user enable --now queued.service
systemctl --user status queued.service --no-pager
curl -fsS http://127.0.0.1:8798/healthz
journalctl --user -u queued.service -f
```
- The unit uses `%h/queued`, so it works for any Linux user and home path.
- Database and uploads stay in `~/queued/data`. Back up `data/queued.db` (and
  `data/` for uploads) while the service is stopped.
- The service writes only under `~/queued/data` (the app creates `data/` on first start).

## 3. Reverse proxy and headers

The app binds loopback. Put one public entry in front of it:

### Cloudflare named tunnel (matches the current setup)
1. Copy `deploy/cloudflared/config.yml.example` to `~/.cloudflared/config.yml`
   and replace the tunnel ID and user path.
2. Point `queuedcs.com` and `www` at the tunnel.
3. Install the named tunnel service instead of the old quick-tunnel unit:
   ```
   cp systemd/cloudflared-queued.service ~/.config/systemd/user/cloudflared-queued.service
   systemctl --user daemon-reload
   systemctl --user enable --now cloudflared-queued.service
   systemctl --user status cloudflared-queued.service --no-pager
   ```
4. Set `PUBLIC_BASE=https://www.queuedcs.com` and restart the app.

`cloudflared` connects from loopback and passes `CF-Connecting-IP` and
`X-Forwarded-For`. The app trusts those headers only from a loopback peer, so
rate limits use the real player IP and a direct remote client cannot spoof them.

### nginx on the same host
1. Copy `deploy/nginx/queued.conf` to `/etc/nginx/conf.d/queued.conf`.
2. Terminate HTTPS in nginx (or put Cloudflare in front and enable
   `real_ip_header CF-Connecting-IP` with Cloudflare's current IP ranges).
3. Run `nginx -t && systemctl reload nginx`.
4. `client_max_body_size 18m` leaves room for tickets with three 3 MB images.
5. Pass `Host`, `X-Real-IP` and `X-Forwarded-For` as in the sample config.
   The app uses these to check request origin and rate limits.

Never expose port 8798 directly to the internet. Open only 80/443 for the proxy
or tunnel, plus the CS2 ports below.

## 4. Official CS2 dedicated server

The official server is installed by SteamCMD and runs as a systemd user service.

1. Install SteamCMD and download app 730 to `~/cs2`:
   `steamcmd +force_install_dir ~/cs2 +login anonymous +app_update 730 validate +quit`.
2. Copy `deploy/cs2/queued.cfg.example` to
   `~/cs2/game/csgo/cfg/queued.cfg` and set `hostname` and `rcon_password` (the
   same value as `CS2_RCON_PASSWORD` in `owner/queued.env`). Leave the GSLT line
   for the next step. Also copy `deploy/cs2/gamemode_competitive_server.cfg` to
   `~/cs2/game/csgo/cfg/gamemode_competitive_server.cfg`. CS2 runs
   `server.cfg`, then Valve's `gamemode_competitive.cfg`, then
   `gamemode_competitive_server.cfg` on every map load; the last file re-runs
   `queued.cfg` so the Queued warmup and match settings are not overwritten by
   Valve's defaults.
3. Install the user service (enable only; it starts after the GSLT is saved):
   ```
   cp systemd/cs2-server.service ~/.config/systemd/user/cs2-server.service
   systemctl --user daemon-reload
   systemctl --user enable cs2-server.service
   ```
   The unit passes `-ip 0.0.0.0` and `-usercon`. Without `-ip 0.0.0.0`, CS2
   binds RCON TCP to the hostname entry (`127.0.1.1`) instead of a usable
   address. The unit caps the server at 3.5 CPU cores, 6 GB RAM and lower
   priority so the web app stays responsive.
4. Create a Game Server Login Token at
   https://steamcommunity.com/dev/managegameservers (App ID 730) and save it
   without pasting it into chat:
   ```
   python3 owner/set_gslt.py
   ```
   From your PC over SSH use `ssh -t agentbox "python3 ~/queued/owner/set_gslt.py"`
   so the token prompt is a real hidden terminal prompt (without `-t`, SSH does
   not allocate a TTY and the token could echo). The helper writes
   `sv_setsteamaccount "..."` into `queued.cfg` (chmod 600) and enables/restarts
   `cs2-server.service`. Check it with
   `systemctl --user status cs2-server.service --no-pager`.
5. Allow inbound UDP 27015 (game) and 27020 (GOTV) in the firewall/router.
   Do not forward TCP 27015 on the router: Source RCON sends the password as
   plain text. With `-ip 0.0.0.0`, CS2 listens for RCON on TCP 27015 on all
   interfaces. On the game-server host install the small host firewall unit so
   only loopback (`127.0.0.1:27015`) can reach RCON:
   ```
   sudo cp systemd/queued-rcon-guard.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now queued-rcon-guard.service
   ```
   For a separate app host, replace the loopback-only rule with one that allows
   TCP 27015 only from that host's IP; never open TCP 27015 to the internet.
   If the home router cannot be configured (for example a Spectrum SAX1V1S
   that only the account holder can manage), use the VPS UDP relay in
   `deploy/RELAY.md`: the public `addr` becomes `<VPS_IP>:27015`, RCON stays
   on `127.0.0.1:27015`, and no router ports are needed.
6. Register the server in Queued and open matchmaking:
   ```
   python3 owner/add_server.py --region NA --addr <public-ip>:27015 --rcon-addr 127.0.0.1:27015 --label "Official NA" --max-matches 1
   python3 owner/set_server.py --addr <public-ip>:27015 --open
   ```
   With Docker Compose, prefix these with `docker compose exec queued` (use
   `host.docker.internal:27015` or the box LAN IP for `--rcon-addr`).
   Matchmaking only opens lobbies for regions that have an online `servers` row,
   and a match is only formed when a server in that region has spare capacity.
   With `--max-matches 1`, ten players wait in `finding` until the running match
   finishes and frees the server.

### Match assignment from the app (RCON)

When the map veto ends, the app sets the match active, picks the reserved server
and sends the match id to the official server: `css_queued_match <matchId>`. It
uses Source RCON on TCP 27015 at the server's `rcon_addr` when set (for a
same-box server, `127.0.0.1:27015`), otherwise at the public `addr`. Players
still connect through the public `addr`.

Set these values:
- `rcon_password` in `~/cs2/game/csgo/cfg/queued.cfg`.
- `CS2_RCON_PASSWORD` in `owner/queued.env` with the same value.
- `-ip 0.0.0.0 -usercon` in the server start line (`systemd/cs2-server.service`
  has it). `-ip 0.0.0.0` is required or RCON binds the hostname entry instead.
- `--rcon-addr 127.0.0.1:27015` on `owner/add_server.py` for a same-box server.
- Firewall: leave TCP 27015 closed on the router; `queued-rcon-guard.service`
  drops non-loopback TCP 27015 on the game host. For a remote app host allow it
  only from that host's IP.

When the push works, the plugin replies `Queued match set to <matchId>` and the
app records a `match_start` row in `server_events` with `processed=1`. If the
server is down or the plugin is not ready, the app records the error and the
matchmaker loop tries again every 15 seconds while the match stays active.

DatHost pay-as-you-go does not use RCON or the home server. Save credentials with
`owner/set_dathost.py` (hidden prompt), then run `owner/dathost_setup.py` to create a
stopped `Queued Template` and NA/EU/ASIA pool rows, and `owner/set_server.py --open`.
The app duplicates the template per match via the DatHost Match API, receives
`server_ready_for_players` / `match_ended` webhooks at `/api/server/event`, applies
the real server stats/ELO, and deletes every duplicate (including cancel/error
paths). DatHost stats cover K/D/A, ADR, HS% and damage; KAST/rating are shown as `—`
for those matches. See `SETUP.md` section 4 and `tests/test_dathost.py`.

### Match reporter plugin (CounterStrikeSharp)

The `QueuedReporter` plugin runs inside the official CS2 server. When a match
ends, it reads the match score, the player stats and the round history, and it
posts one `match_end` payload to `POST /api/server/event` with `SERVER_API_KEY`.
The app stores the stats, sets the winner, updates ELO and marks the match
finished. A second report for the same match is ignored (`already finished`).

The app tells the server the match id with the RCON push above, so the plugin
does not need to find the match itself. The plugin saves the id in
`queued_match.txt` in its plugin folder. A map change or a server restart keeps
the id until the match is reported. The server must still run the match (warmup
ended, or a match plugin such as MatchZy).

If no push arrives, the plugin falls back to the active match for `ServerAddr`
or the fixed `MatchId` in its config. The console command `css_queued_match`
stays available as a manual fallback.

1. Install Metamod:Source **2.0 dev** (not the 1.12 stable build, which is for
   Source 1 and will not load in CS2) and CounterStrikeSharp (the
   `with-runtime` build) into `~/cs2/game/csgo/`:
   - Download `mmsource-2.0.0-git1494-linux.tar.gz` (or a newer 2.0.0 dev build)
     from https://www.sourcemm.net/downloads.php?branch=master and extract its
     `addons/` into `~/cs2/game/csgo/`.
   - Download the CounterStrikeSharp `with-runtime` Linux zip and extract its
     `addons/` into `~/cs2/game/csgo/`. This must add
     `addons/counterstrikesharp/` **and**
     `addons/metamod/counterstrikesharp.vdf`; without the vdf Metamod loads but
     CounterStrikeSharp does not.
   - In `~/cs2/game/csgo/gameinfo.gi`, add
     `Game	csgo/addons/metamod` directly under the
     `Game_LowViolence csgo_lv` line, **before** `Game csgo`. Metamod must be
     the first SearchPaths entry or it will not load.
2. Install the .NET 10 SDK on the host or build on another machine. The
   CounterStrikeSharp 1.0.381 `with-runtime` build runs on .NET 10, so the
   plugin targets `net10.0` (for a different CounterStrikeSharp release, change
   `TargetFramework` in `QueuedReporter.csproj` to match its runtime).
3. Build the plugin:
   ```
   cd ~/queued/cs2-plugin/QueuedReporter
   dotnet build -c Release
   ```
   The build file reads `CounterStrikeSharp.API.dll` from
   `~/cs2/game/csgo/addons/counterstrikesharp/api/` by default. For another path,
   add `-p:CssApiPath=/path/to/CounterStrikeSharp.API.dll`.
4. Copy the plugin files. The folder name must match the DLL name:
   ```
   mkdir -p ~/cs2/game/csgo/addons/counterstrikesharp/plugins/QueuedReporter
   cp bin/Release/net10.0/QueuedReporter.dll \
      bin/Release/net10.0/QueuedReporter.deps.json \
      ~/cs2/game/csgo/addons/counterstrikesharp/plugins/QueuedReporter/
   ```
5. Create the plugin config from the example:
   ```
   mkdir -p ~/cs2/game/csgo/addons/counterstrikesharp/configs/plugins/QueuedReporter
   cp ~/queued/cs2-plugin/QueuedReporter/QueuedReporter.example.json \
      ~/cs2/game/csgo/addons/counterstrikesharp/configs/plugins/QueuedReporter/QueuedReporter.json
   chmod 600 ~/cs2/game/csgo/addons/counterstrikesharp/configs/plugins/QueuedReporter/QueuedReporter.json
   ```
   Edit `QueuedReporter.json`:
   - `ApiBase`: `https://www.queuedcs.com`, or `http://127.0.0.1:8798` when the app is
     on the same host and the app listens on loopback.
   - `ServerAddr`: the same value passed to `owner/add_server.py --addr`.
   - `ServerApiKey`: the same value as `SERVER_API_KEY` in `owner/queued.env`.
   - `MatchId`: leave empty. The app sends the match id over RCON. Set it only
     for a fixed test match.
6. Restart the server (`systemctl --user restart cs2-server.service`) or run
   `css_plugins reload QueuedReporter` in the server console.
7. Check the plugin:
   - `css_plugins list` in the server console shows `QueuedReporter`.
   - At veto end the server console shows `Queued match set to <id>`, and the
     app has a `match_start` row in `server_events` with `processed=1`.
   - At match start the server log shows `assigned match <id>` and
     `tracking match <id> with N players`.
   - At match end the server log shows `match <id> reported` and the app log
     shows the `match_end` result.
8. If no push arrives, check `CS2_RCON_PASSWORD`, `rcon_password`, `-usercon`
   and the firewall for TCP 27015. `server_events` shows the `match_start`
   error. You can also set the match by hand from the server console only:
   ```
   css_queued_match <matchId>
   ```
   That command resets tracking and looks up the roster for that match.

`GET /api/server/match?addr=<addr>` or `?matchId=<id>` returns the active match
and its player roster. It needs the same `SERVER_API_KEY` header:
```
curl -fsS "http://127.0.0.1:8798/api/server/match?addr=<public-ip>:27015" \
  -H "Authorization: Bearer $SERVER_API_KEY"
```

Test the app side of the payload without a game server:
```
python3 tests/test_cs2_plugin.py
```
The test covers the roster lookup, a bad key (401), an unknown address (404),
the `match_end` payload (stats, winner, ELO), and a duplicate report.

### Result reporting payload

All match results and stats must come from this server. The server plugin posts
the payload below with the shared key. To try one by hand:

```
curl -fsS -X POST http://127.0.0.1:8798/api/server/event \
  -H "Authorization: Bearer $SERVER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "matchId": "<match id>",
    "event": "match_end",
    "teams": {"T1": 16, "T2": 12},
    "players": [
      {"steamid64": "7656119...", "team": "T1", "kills": 20, "deaths": 10, "assists": 4, "adr": 92.5, "hs_pct": 48, "kast": 74, "rating": 1.25}
    ]
  }'
```
Use the public URL (`https://www.queuedcs.com/api/server/event`) if the game server
is on another host. Send every player and both teams. A partial payload does not
finish the match; player reports never change ELO.

## 5. Health checks

`GET /healthz` is public, returns JSON and does not expose secrets:
- `200 {"ok": true}` when SQLite can read the database schema.
- `503 {"ok": false}` when the database cannot be opened or is broken.

It bypasses `PRIVATE_ACCESS_KEY`, so Docker, systemd, nginx and uptime monitors
can probe it:
```
curl -fsS --max-time 5 http://127.0.0.1:8798/healthz
```
- Docker Compose and the image run this probe every 30 seconds.
- For systemd, add a timer or an external monitor that runs the same `curl`.
- Check the CS2 service with `systemctl --user status cs2-server.service` and the
  game server port with `ss -lunp | grep 27015` or from a client console.
