"""Server inventory/capacity: rcon_addr migration, reservation, capacity, region gating."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402
import matchmaker  # noqa: E402

TMP = Path("/tmp/qserverstest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()


def add_user(conn, n):
    sid = "7656119800002" + str(1000 + n)
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,elo,peak_elo,region) "
        "VALUES (?,?,?,?,?,?,1000,1000,'NA')",
        (sid, n, "SRVCODE" + str(n).zfill(2), "S" + str(n), now, now),
    )
    return sid


def add_finding(conn, start, region="NA"):
    for n in range(start, start + 10):
        sid = add_user(conn, n)
        conn.execute(
            "INSERT INTO lobbies (id,code,region,mode,host,state,map_prefs,host_ready,guest_ready,search_started_at,created_at,updated_at) "
            "VALUES (?,?,?,'solo',?,'finding','[]',1,0,?,?,?)",
            ("SL" + str(n), "SC" + str(n), region, sid, now + n, now + n, now + n),
        )


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    # Migration from an older servers table without rcon_addr.
    conn.execute("ALTER TABLE servers DROP COLUMN rcon_addr")
    db.migrate(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(servers)")}
    assert "rcon_addr" in cols, cols
    print("rcon_addr migration: ok")

    # Capacity 1: one match reserves the server, the next 10 wait for a free server.
    conn.execute(
        "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
        "VALUES ('srv1','Home NA','NA','manual','','203.0.113.20:27015','127.0.0.1:27015','steam://connect/203.0.113.20:27015','online',1,?,?)",
        (now, now),
    )
    add_finding(conn, 1)
    conn.commit()
    made = matchmaker.form_matches(conn)
    assert len(made) == 1, made
    row = conn.execute("SELECT server_id, state FROM matches WHERE id=?", (made[0],)).fetchone()
    assert row["server_id"] == "srv1" and row["state"] == "accepting"
    assert matchmaker.pick_server(conn, "NA") == {}
    print("reserved capacity: ok")

    add_finding(conn, 11)
    conn.commit()
    assert matchmaker.form_matches(conn) == [], "no server free; must not form an unhostable match"
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM lobbies WHERE state='finding' AND region='NA'").fetchone()[0] == 10
    print("waits for capacity: ok")

    # Cancelling the accepting match releases the server for the next 10.
    conn.execute("UPDATE matches SET state='cancelled' WHERE id=?", (made[0],))
    conn.commit()
    assert matchmaker.pick_server(conn, "NA")["id"] == "srv1"
    made2 = matchmaker.form_matches(conn)
    assert len(made2) == 1 and made2[0] != made[0], made2
    print("capacity released: ok")

    # max_matches=2 allows two concurrent reservations, then blocks the third.
    conn.execute("UPDATE servers SET max_matches=2 WHERE id='srv1'")
    add_finding(conn, 21)
    conn.commit()
    made3 = matchmaker.form_matches(conn)
    assert len(made3) == 1, made3
    add_finding(conn, 31)
    conn.commit()
    assert matchmaker.form_matches(conn) == []
    print("max_matches honored: ok")

    # EU has no server, so 10 EU searchers must not form a match.
    add_finding(conn, 41, region="EU")
    conn.commit()
    assert matchmaker.form_matches(conn) == []
    print("region server required: ok")

    # A finished match frees capacity.
    conn.execute("UPDATE matches SET state='finished' WHERE id=?", (made2[0],))
    conn.commit()
    assert matchmaker.pick_server(conn, "NA")["id"] == "srv1"
    print("finished match frees server: ok")

# GSLT helper replaces the token in queued.cfg without echoing it.
cfg = TMP / "queued.cfg"
cfg.write_text('hostname "Queued Official"\nsv_setsteamaccount "OLD"\nrcon_password "keep"\n', encoding="utf-8")
token = "A1B2C3D4E5F6G7H8I9J0K1L2M3N4O5P6"
helper = str(ROOT / "owner" / "set_gslt.py")
res = subprocess.run(
    [sys.executable, helper, "--cfg", str(cfg), "--no-restart"],
    input=token + "\n", capture_output=True, text=True,
)
assert res.returncode == 0, res.stderr
text = cfg.read_text(encoding="utf-8")
assert 'sv_setsteamaccount "' + token + '"' in text and "OLD" not in text and 'rcon_password "keep"' in text
assert token not in res.stdout and token not in res.stderr
res_bad = subprocess.run(
    [sys.executable, helper, "--cfg", str(cfg), "--no-restart"],
    input="not a token!\n", capture_output=True, text=True,
)
assert res_bad.returncode == 1
assert cfg.read_text(encoding="utf-8") == text
print("set_gslt helper: ok")

# Official server files: usable RCON binding, loopback-only RCON, held warmup.
tpl = (ROOT / "deploy" / "cs2" / "queued.cfg.example").read_text(encoding="utf-8")
assert "mp_warmuptime 600" in tpl and "mp_warmup_pausetimer 1" in tpl
assert "mp_warmuptime_all_players_connected 0" in tpl
assert "mp_match_end_changelevel 1" in tpl and "mp_match_end_restart 0" in tpl
assert "mp_endmatch_votenextmap 0" in tpl and "mp_match_restart_delay 10" in tpl
mode_cfg = (ROOT / "deploy" / "cs2" / "gamemode_competitive_server.cfg").read_text(encoding="utf-8")
assert "exec queued.cfg" in mode_cfg
svc = (ROOT / "systemd" / "cs2-server.service").read_text(encoding="utf-8")
assert "-ip 0.0.0.0" in svc and "-usercon" in svc
guard = (ROOT / "systemd" / "queued-rcon-guard.service").read_text(encoding="utf-8")
assert "--dport 27015" in guard and "! -i lo" in guard and "DROP" in guard
print("official server config/units: ok")

# VPS relay kit: UDP-only forwarding, WireGuard keepalive, no TCP relay.
relay_dir = ROOT / "deploy" / "relay"
vps_sh = relay_dir / "vps-setup.sh"
home_sh = relay_dir / "home-setup.sh"
vps_txt = vps_sh.read_text(encoding="utf-8")
home_txt = home_sh.read_text(encoding="utf-8")
for port in ("27015", "27020"):
    assert f"-p udp --dport {port} -j DNAT --to-destination ${{HOME_TUNNEL_IP}}:{port}" in vps_txt
    assert f"tcp --dport {port} -j DNAT" not in vps_txt
assert "MASQUERADE" in vps_txt and "net.ipv4.ip_forward=1" in vps_txt
assert "AllowedIPs = ${HOME_TUNNEL_IP}/32" in vps_txt and "ListenPort = ${WG_PORT}" in vps_txt
assert "PersistentKeepalive = 25" in home_txt and "AllowedIPs = ${VPS_TUNNEL_IP}/32" in home_txt
assert "Address = ${HOME_TUNNEL_IP}/24" in home_txt and "Endpoint = ${VPS_IP}:51820" in home_txt
assert "wg genkey" in home_txt and "wg genkey" in vps_txt
for sh in (vps_sh, home_sh):
    res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
print("vps relay kit: ok")

print("SERVERS TEST: ALL PASS")
