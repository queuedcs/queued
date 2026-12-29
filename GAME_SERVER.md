# Game server plan

For the full Linux setup (systemd unit, config template, firewall ports and
result reporting to `POST /api/server/event`), see `deploy/LINUX.md`.

## Where it runs
- **Never on the gaming PC.** The client can run there, but matches are hosted elsewhere.
- First choice: the Linux box (OptiPlex). It has 20 cores, 14 GB RAM and plenty of disk. The site uses
  about 25 MB, so one CS2 server fits comfortably.
- Grow later: a cheap VPS or DatHost servers in other regions once there is real demand.

## Resource caps
`systemd/cs2-server.service` limits the game server to 3.5 CPU cores, 6 GB RAM and a lower priority.
That leaves 16+ cores for the site. Register the server with `--max-matches 1` so the site never assigns
two matches to the same instance.

## Setup (owner)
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
6. Register it:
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
