# Game server plan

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
2. Sign in to Steam once for the server files, and create a Game Server Login Token (GSLT) for the
   server account.
3. Put a `queued.cfg` in `~/cs2/game/cs2/cfg/` with the competitive settings
   (round time, buy time, overtime, max rounds, `sv_setsteamaccount`).
4. Forward 27015 UDP/TCP (and GOTV 27020) on the router to the Linux box.
5. Copy `systemd/cs2-server.service` to `~/.config/systemd/user/`, run
   `systemctl --user daemon-reload && systemctl --user enable --now cs2-server.service`.
6. Register it:
   `python3 owner/add_server.py --region NA --addr <public-ip>:27015 --label "Home NA" --max-matches 1`.
7. The site assigns it when a veto finishes and shows the `connect IP:PORT` command.

## More than one instance
Run a second copy on port 27016 with its own unit and a second `add_server.py` entry. Keep
`max_matches 1` per instance unless the box is clearly idle.

## Player-hosted servers
Use them only for casual games. A host controls the server and could fake results or stats, so they
must never feed ranked ELO or rewards.
