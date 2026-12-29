#!/usr/bin/env python3
"""Owner-only: prepare DatHost templates and NA/EU/ASIA pool rows.

Run after owner/set_dathost.py has saved the DatHost account email/password:
  ssh -t agentbox "python3 ~/queued/owner/dathost_setup.py"
  python3 owner/dathost_setup.py --show

Creates one stopped, deletion-protected CS2 template (billed only while running)
and registers a DatHost pool server row per play region. Per-match servers are
duplicated from the template and deleted by the app after every match.
"""
from __future__ import annotations

import argparse
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from config import CFG, PLAY_REGIONS  # noqa: E402
from db import connect, now  # noqa: E402

TEMPLATE_USER_DATA = "queued:template"
TEMPLATE_NAME = "Queued Template"


def _int_cfg(key: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(str(CFG.get(key, default)).strip())
    except (TypeError, ValueError):
        value = default
    return max(lo, min(hi, value))


def ensure_template() -> tuple[str, bool]:
    import dathost
    servers = dathost.list_servers()
    template = next(
        (s for s in servers if isinstance(s, dict) and s.get("game") == "cs2"
         and str(s.get("user_data") or "") == TEMPLATE_USER_DATA),
        None,
    )
    created = False
    slots = _int_cfg("DATHOST_SLOTS", 11, 5, 64)
    autostop = _int_cfg("DATHOST_AUTOSTOP_MINUTES", 15, 5, 240)
    settings = {
        "name": TEMPLATE_NAME,
        "deletion_protection": "true",
        "autostop": "true",
        "autostop_minutes": str(autostop),
        "cs2_settings.slots": str(slots),
        "cs2_settings.game_mode": "competitive",
        "cs2_settings.disable_bots": "true",
        "cs2_settings.enable_gotv": "false",
        # Live DatHost rejects a CS2 server create without an RCON password.
        "cs2_settings.rcon": secrets.token_hex(16),
    }
    if not template:
        fields = dict(settings)
        fields.update({
            "game": "cs2",
            "user_data": TEMPLATE_USER_DATA,
            "location": dathost.location_for("NA"),
        })
        template = dathost.create_server(fields)
        created = True
        if not template.get("id"):
            raise RuntimeError("DatHost did not return an id for the template server")
    tid = str(template["id"])
    current = dathost.get_server(tid)
    if current.get("on"):
        dathost.stop_server(tid)
        print("Stopped template", tid, "(kept off; stopped servers cost nothing)")
    # Re-apply the protected, stopped settings; template is off so this does not restart a running match server.
    dathost.update_server(tid, settings)
    try:
        dathost.sync_files(tid)
    except Exception as exc:
        print("Warning: template sync-files failed:", str(exc)[:200])
    return tid, created


def upsert_pools(conn, template_id: str) -> list[dict]:
    import dathost
    max_matches = _int_cfg("DATHOST_POOL_MAX_MATCHES", 25, 1, 100)
    out = []
    for region in PLAY_REGIONS:
        row = conn.execute(
            "SELECT id FROM servers WHERE provider='dathost' AND region=? ORDER BY created_at ASC LIMIT 1",
            (region,),
        ).fetchone()
        if row:
            sid = row["id"]
            conn.execute(
                """UPDATE servers SET label=CASE WHEN label='' THEN ? ELSE label END, provider='dathost',
                   provider_ref=?, addr='', rcon_addr='', connect_url='', status='online', max_matches=?, last_seen_at=?
                   WHERE id=?""",
                (f"DatHost {region}", template_id, max_matches, now(), sid),
            )
        else:
            sid = "dathost-" + region.lower()
            conn.execute(
                """INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at)
                   VALUES (?,?,?,?,?,'','','','online',?,?,?)""",
                (sid, f"DatHost {region}", region, "dathost", template_id, max_matches, now(), now()),
            )
        out.append({
            "id": sid, "region": region, "location": dathost.location_for(region),
            "template_id": template_id, "max_matches": max_matches,
        })
    conn.commit()
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true", help="show account balance and registered DatHost pools")
    ap.add_argument("--no-restart", action="store_true", help="do not restart queued.service after updating pools")
    args = ap.parse_args()
    import dathost
    if not dathost.configured():
        print("DatHost credentials are not configured. Run: python3 owner/set_dathost.py", file=sys.stderr)
        sys.exit(1)
    missing = [k for k in ("SERVER_API_KEY", "PUBLIC_BASE") if not (CFG.get(k) or "").strip()]
    if missing:
        print("Cannot enable DatHost pools; missing config: " + ", ".join(missing), file=sys.stderr)
        print("Set these in owner/queued.env before running this helper.", file=sys.stderr)
        sys.exit(1)
    try:
        acct = dathost.account_info()
    except Exception as exc:
        print("DatHost account check failed:", str(exc)[:200], file=sys.stderr)
        sys.exit(1)
    print("DatHost account:", acct.get("email") or CFG.get("DATHOST_EMAIL"), "| credits:", acct.get("credits", 0))
    try:
        credits = float(acct.get("credits") or 0)
    except (TypeError, ValueError):
        credits = 0.0
    if credits <= 0:
        print("WARNING: DatHost credits are 0. Add credits at https://dathost.com/control-panel/add-credits before matches can start.")
    with connect() as conn:
        if args.show:
            for r in conn.execute("SELECT id,label,region,provider,provider_ref,status,max_matches FROM servers WHERE provider='dathost' ORDER BY region"):
                print(dict(r))
            return
        try:
            template_id, created = ensure_template()
        except Exception as exc:
            print("Could not create/update the DatHost template:", str(exc)[:300], file=sys.stderr)
            print("If the error mentions credits or payment, add credits on DatHost and run this again.", file=sys.stderr)
            sys.exit(1)
        print(("Created" if created else "Using existing"), "template:", template_id)
        pools = upsert_pools(conn, template_id)
    print("Pool rows:")
    for p in pools:
        print("  {region}: {id} -> {location} (template {template_id}, max {max_matches} concurrent)".format(**p))
    if not args.no_restart:
        unit = Path.home() / ".config" / "systemd" / "user" / "queued.service"
        if unit.exists():
            res = subprocess.run(["systemctl", "--user", "restart", "queued.service"], capture_output=True, text=True)
            if res.returncode == 0:
                print("Restarted queued.service.")
            else:
                print("Warning: could not restart queued.service:", (res.stderr or res.stdout).strip()[:200])
        else:
            print("queued.service unit not installed; restart it manually so it loads the credentials.")
    print("Next: open matchmaking with  python3 owner/set_server.py --open")
    print("Per-match servers are duplicated on demand and deleted automatically after each match.")


if __name__ == "__main__":
    main()
