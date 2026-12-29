# Game server plan

For the full Linux setup (systemd unit, config template, firewall ports and
result reporting to `POST /api/server/event`), see `deploy/LINUX.md`.

## Where it runs
- **Never on the gaming PC.** The web app runs in players' browsers; matches are hosted elsewhere.
- Official route: **DatHost pay-as-you-go Match API** for NA/EU/ASIA (template stopped
  between matches; per-match servers duplicated in the region and deleted after each
  match). Setup is in `SETUP.md` section 4; no router change or GSLT is needed.
- Fallback / local dev: the Linux box (OptiPlex) with a VPS UDP relay
  (`deploy/RELAY.md`) when the home router cannot be changed. It has 20 cores, 14 GB
  RAM and plenty of disk and keeps the plugin/RCON flow for a real self-hosted server.

## Resource caps
`systemd/cs2-server.service` limits the game server to 3.5 CPU cores, 6 GB RAM and a lower priority.
That leaves 16+ cores for the site. Register the server with `--max-matches 1` so the site never assigns
two matches to the same instance.

## Setup (DatHost pay-as-you-go, recommended)
1. Create a DatHost account with email + password (not social login), verify the
   email and add a small credit balance on DatHost.
2. `ssh -t agentbox "python3 ~/queued/owner/set_dathost.py"` (hidden password prompt;
   saves `DATHOST_EMAIL` / `DATHOST_PASSWORD` in `owner/secrets.json`, chmod 600).
3. `ssh -t agentbox "python3 ~/queued/owner/dathost_setup.py"` (creates/reuses the
   stopped protected `Queued Template`, registers `dathost-na` / `dathost-eu` /
   `dathost-asia`, prints credits and locations).
4. `python3 ~/queued/owner/set_server.py --open`.
5. Players' browsers ping available DatHost locations in their region over WebSocket
   (`wss://<location>.dathost.net/console-server/`, 5 pings, median). When 10 players
   form a match, Queued stores the location with the lowest average real ping on the
   match (region default as fallback). Map veto rules: 10-map pool, alternating bans
   leave the last two, next captain picks the final map, and that team starts on T side.
6. Every final pick: the worker duplicates the template into the chosen location
   (falling back to the region default if DatHost can't place it), starts the
   DatHost match, fills the connect address when ready, applies real stats/ELO on
   `match_ended`, and deletes the duplicate. Cancels/failures/orphans are deleted too;
   `autostop` is the backup. KAST/rating show `—` for DatHost matches (not reported).

## Setup (self-hosted Linux box + VPS relay, fallback)
1. Install SteamCMD and download the CS2 dedicated server (app 730) to `~/cs2`.
2. Create a Game Server Login Token (GSLT) for App ID 730 at
   https://steamcommunity.com/dev/managegameservers and save it with
   `ssh -t agentbox "python3 ~/queued/owner/set_gslt.py"` (hidden TTY prompt;
   never paste the token in chat or Git).
3. Put `queued.cfg` (from `deploy/cs2/queued.cfg.example`) and
   `gamemode_competitive_server.cfg` in `~/cs2/game/csgo/cfg/`. The mode
   `_server.cfg` re-runs `queued.cfg` after Valve's mode defaults, holds warmup
   until all 10 rostered players connect, and resets the map for the next match.
4. Forward only UDP 27015 (game) and UDP 27020 (GOTV) on the router to the Linux
   box's reserved LAN IP. Do not forward TCP 27015. CS2 runs with
   `-ip 0.0.0.0` so RCON is usable, and `systemd/queued-rcon-guard.service`
   drops non-loopback TCP 27015 on the host. On the Spectrum SAX1V1S router
   there is no local admin page and no UPnP IGD on the LAN: the port rules and
   the IP reservation (for Ethernet MAC `e8:cf:83:25:00:4e` -> `192.168.1.31`)
   are set only in the My Spectrum app / spectrum.net under the Spectrum
   account holder's login: Services -> Router -> Advanced Settings -> Port
   Forwarding & IP Reservations. If the router cannot be changed, a small VPS
   can relay UDP 27015/27020 over WireGuard instead with no router access:
   see `deploy/RELAY.md`.
5. Copy `systemd/cs2-server.service` to `~/.config/systemd/user/`, run
   `systemctl --user daemon-reload && systemctl --user enable --now cs2-server.service`.
6. The `QueuedReporter` plugin switches to the vetoed map (including Cache and Cobblestone), enforces the Queued teams, and makes the final-map picker start T side before ending warmup. Register it:
   `python3 owner/add_server.py --region NA --addr <public-ip>:27015 --rcon-addr 127.0.0.1:27015 --label "Home NA" --max-matches 1`.
7. Open matchmaking with `python3 owner/set_server.py --addr <public-ip>:27015 --open`.
   Lobbies in a region without an online server stay in `waiting`/`finding`, and
   no match forms until a server in that region has spare capacity. When a veto
   finishes, the site sends the match id to the server over local RCON
   (`CS2_RCON_PASSWORD` in `owner/queued.env`, same as `rcon_password`) and shows
   the `connect IP:PORT` command. See `deploy/LINUX.md` for the plugin and RCON setup.

## More than one instance
Run a second copy on port 27016 with its own unit and a second `add_server.py` entry. Keep
`max_matches 1` per instance unless the box is clearly idle.

## Player-hosted servers
Use them only for casual games. A host controls the server and could fake results or stats, so they
must never feed ranked ELO or rewards.
