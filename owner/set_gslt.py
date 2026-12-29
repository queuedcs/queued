#!/usr/bin/env python3
"""Save the Steam Game Server Login Token (GSLT) and restart the CS2 service.

Run on the Linux game-server host. The token is read from a hidden prompt (or
stdin when piped) and is never printed or written to shell history. From another
machine allocate a TTY so the prompt is hidden:

  ssh -t agentbox "python3 ~/queued/owner/set_gslt.py"
  python3 owner/set_gslt.py
  python3 owner/set_gslt.py --cfg /path/to/queued.cfg --no-restart
"""
import argparse
import getpass
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

DEFAULT_CFG = Path.home() / "cs2" / "game" / "csgo" / "cfg" / "queued.cfg"
SERVICE = "cs2-server.service"


def read_token() -> str:
    if sys.stdin.isatty():
        token = getpass.getpass("Steam GSLT (hidden): ")
    else:
        token = sys.stdin.readline()
    return token.strip()


def apply_token(cfg_path: Path, token: str) -> None:
    lines = cfg_path.read_text(encoding="utf-8").splitlines()
    new_line = 'sv_setsteamaccount "' + token + '"'
    out, replaced = [], False
    for line in lines:
        if re.match(r"^\s*sv_setsteamaccount\b", line):
            if not replaced:
                out.append(new_line)
                replaced = True
            continue
        out.append(line)
    if not replaced:
        out.append(new_line)
    cfg_path.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.chmod(cfg_path, stat.S_IRUSR | stat.S_IWUSR)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", default=str(DEFAULT_CFG))
    ap.add_argument("--no-restart", action="store_true")
    args = ap.parse_args()
    cfg_path = Path(args.cfg).expanduser()
    if not cfg_path.is_file():
        print("Config not found:", cfg_path, file=sys.stderr)
        sys.exit(1)
    token = read_token()
    if not re.fullmatch(r"[A-Za-z0-9_\-]{16,64}", token):
        print("That does not look like a Steam GSLT (expected 16-64 letters/digits).", file=sys.stderr)
        sys.exit(1)
    apply_token(cfg_path, token)
    print("GSLT saved to", cfg_path)
    if args.no_restart:
        return
    unit = Path.home() / ".config" / "systemd" / "user" / SERVICE
    if not unit.exists():
        print("Service unit not installed yet:", unit)
        print("Install it and start it, then restart with: systemctl --user restart " + SERVICE)
        return
    for cmd in (["systemctl", "--user", "daemon-reload"],
                ["systemctl", "--user", "enable", SERVICE],
                ["systemctl", "--user", "restart", SERVICE]):
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print("Command failed:", " ".join(cmd))
            print((res.stderr or res.stdout).strip())
            sys.exit(1)
    print("Restarted", SERVICE)


if __name__ == "__main__":
    main()
