"""CS2 server plugin contract: match lookup, SERVER_API_KEY, match_end payload,
and the RCON match-start push to the official server."""
import json
import shutil
import socket
import struct
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import cs2_rcon  # noqa: E402
import db  # noqa: E402
from config import MAP_POOL  # noqa: E402

TMP = Path("/tmp/qcs2plugintest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"

A = "76561198000000101"
B = "76561198000000102"
MID = "cs2pluginmatch"
ADDR = "203.0.113.10:27015"
KEY = "test-server-key"
now = db.now()

saved_key = app.CFG.get("SERVER_API_KEY")
app.CFG["SERVER_API_KEY"] = KEY
try:
    with db.connect() as conn:
        conn.executescript(db.SCHEMA)
        db.migrate(conn)
        for i, (sid, name) in enumerate([(A, "Alpha"), (B, "Bravo")], 1):
            conn.execute(
                "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region,elo,peak_elo) "
                "VALUES (?,?,?,?,?,?, 'NA', 1000, 1000)",
                (sid, i, "CS2CODE0" + str(i), name, now, now),
            )
        conn.execute(
            "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at,server_addr) "
            "VALUES (?,?,?,?,?, 'active',?,?)",
            (MID, "NA", "solo", "", "Mirage", now, ADDR),
        )
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) "
            "VALUES (?,?, '', '', 1000, 1000, 0)",
            (MID, A),
        )
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) "
            "VALUES (?,?, '', '', 1000, 1000, 0)",
            (MID, B),
        )
        conn.execute("UPDATE match_players SET team='T1' WHERE match_id=? AND steamid64=?", (MID, A))
        conn.execute("UPDATE match_players SET team='T2' WHERE match_id=? AND steamid64=?", (MID, B))
        conn.commit()

    captured = {}
    h = object.__new__(app.Handler)
    h.headers = {"Authorization": "Bearer " + KEY}
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)

    # 1. Plugin looks up the active match by server address.
    h.server_match_info({"addr": [ADDR]})
    assert captured["status"] == 200, captured
    match = captured["obj"]["match"]
    print("match lookup:", match["id"], [(p["steamid64"], p["team"]) for p in match["players"]])
    assert match["id"] == MID and len(match["players"]) == 2
    assert {p["team"] for p in match["players"]} == {"T1", "T2"}

    # 2. Bad key and unknown address are rejected.
    h.headers = {"Authorization": "Bearer wrong-key"}
    h.server_match_info({"addr": [ADDR]})
    assert captured["status"] == 401, captured
    h.headers = {"Authorization": "Bearer " + KEY}
    h.server_match_info({"addr": ["203.0.113.99:27015"]})
    assert captured["status"] == 404, captured

    # 3. Payload shape the QueuedReporter plugin sends at match end.
    payload = {
        "matchId": MID,
        "event": "match_end",
        "teams": {"T1": 13, "T2": 8},
        "players": [
            {"steamid64": A, "team": "T1", "kills": 21, "deaths": 12, "assists": 5,
             "adr": 94.2, "hs_pct": 47.6, "kast": 76.2, "rating": 1.31},
            {"steamid64": B, "team": "T2", "kills": 14, "deaths": 18, "assists": 3,
             "adr": 71.5, "hs_pct": 35.7, "kast": 61.9, "rating": 0.86},
        ],
    }
    raw = json.dumps(payload).encode("utf-8")

    class Body:
        def read(self, _n):
            return raw

    h.rfile = Body()
    h.headers = {
        "Authorization": "Bearer " + KEY,
        "Content-Length": str(len(raw)),
        "Content-Type": "application/json",
    }
    captured.clear()
    h.server_event()
    print("match_end response:", captured)
    assert captured["status"] == 200 and captured["obj"]["ok"] is True, captured
    assert captured["obj"]["result"] == "applied", captured

    with db.connect() as conn:
        row = conn.execute("SELECT state FROM matches WHERE id=?", (MID,)).fetchone()
        stats = conn.execute(
            "SELECT steamid64, result, kills, deaths, assists, adr, hs_pct, kast, rating, confirmed "
            "FROM match_players WHERE match_id=? ORDER BY steamid64", (MID,)
        ).fetchall()
        teams = conn.execute(
            "SELECT team, result FROM match_results WHERE match_id=? ORDER BY team", (MID,)
        ).fetchall()
        ev = conn.execute("SELECT kind, processed FROM server_events WHERE match_id=?", (MID,)).fetchall()
        users = conn.execute("SELECT steamid64, elo FROM users ORDER BY steamid64").fetchall()
        print("match state:", row["state"], "teams:", [dict(t) for t in teams])
        print("stored stats:", [dict(s) for s in stats])
        assert row["state"] == "finished", dict(row)
        assert [dict(t) for t in teams] == [{"team": "T1", "result": "W"}, {"team": "T2", "result": "L"}]
        by = {s["steamid64"]: dict(s) for s in stats}
        assert by[A]["result"] == "W" and by[B]["result"] == "L"
        assert by[A]["confirmed"] == 1 and by[B]["confirmed"] == 1
        assert by[A]["kills"] == 21 and by[A]["adr"] == 94.2 and by[A]["kast"] == 76.2
        assert by[B]["rating"] == 0.86
        assert all(e["processed"] == 1 for e in ev)
        elo = {u["steamid64"]: u["elo"] for u in users}
        print("elo:", elo)
        assert elo[A] == 1035 and elo[B] == 965

    # 4. A duplicate report does not replay ELO or create duplicate results.
    captured.clear()
    h.server_event()
    print("duplicate response:", captured)
    assert captured["status"] == 200 and captured["obj"]["result"] == "already finished"
    with db.connect() as conn:
        assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (A,)).fetchone()["elo"] == 1035
        assert conn.execute("SELECT COUNT(*) FROM match_results WHERE match_id=?", (MID,)).fetchone()[0] == 2

    # 5. The app sends the starting match id to the official server over RCON.
    class FakeRcon:
        def __init__(self, password):
            self.password = password
            self.commands = []
            self.sock = socket.socket()
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.sock.bind(("127.0.0.1", 0))
            self.sock.listen(5)
            self.addr = "127.0.0.1:%d" % self.sock.getsockname()[1]
            self.stop = False
            self.thread = threading.Thread(target=self.serve, daemon=True)
            self.thread.start()

        @staticmethod
        def pack(req_id, kind, body):
            data = body.encode("utf-8") + b"\x00\x00"
            return struct.pack("<iii", len(data) + 8, req_id, kind) + data

        @staticmethod
        def recv_exact(conn, n):
            buf = b""
            while len(buf) < n:
                chunk = conn.recv(n - len(buf))
                if not chunk:
                    return None
                buf += chunk
            return buf

        def read(self, conn):
            head = self.recv_exact(conn, 4)
            if not head:
                return None
            (size,) = struct.unpack("<i", head)
            payload = self.recv_exact(conn, size)
            rid, kind = struct.unpack("<ii", payload[:8])
            body = payload[8:-2].decode("utf-8", "replace") if len(payload) > 10 else ""
            return rid, kind, body

        def serve(self):
            self.sock.settimeout(0.5)
            while not self.stop:
                try:
                    conn, _ = self.sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with conn:
                    conn.settimeout(2)
                    while True:
                        try:
                            pkt = self.read(conn)
                        except Exception:
                            break
                        if not pkt:
                            break
                        rid, kind, body = pkt
                        if kind == 3:
                            conn.sendall(self.pack(rid, 0, ""))
                            if body == self.password:
                                conn.sendall(self.pack(rid, 2, ""))
                                continue
                            conn.sendall(self.pack(-1, 2, ""))
                            break
                        if kind == 2:
                            self.commands.append(body)
                            last = body.split()[-1] if body.split() else ""
                            conn.sendall(self.pack(rid, 0, "Queued match set to " + last))
                            break

        def close(self):
            self.stop = True
            try:
                self.sock.close()
            except OSError:
                pass

    fake = FakeRcon("rcon-secret")
    saved_rcon = app.CFG.get("CS2_RCON_PASSWORD")
    app.CFG["CS2_RCON_PASSWORD"] = "rcon-secret"
    try:
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO servers (id,label,region,provider,provider_ref,addr,connect_url,status,max_matches,last_seen_at,created_at) "
                "VALUES ('srv1','Official NA','NA','manual','',?,?,'online',1,?,?)",
                (fake.addr, "steam://connect/" + fake.addr, now, now),
            )
            # Match in veto: 8 bans leave the last two maps; T1 captain picks the final map, starts T, and activates srv1.
            VMID = "cs2vetopush"
            conn.execute(
                "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at) VALUES (?,?,?,?,?,'veto',?)",
                (VMID, "NA", "solo", "", "", now),
            )
            conn.execute(
                "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES (?,?, 'T1','',1000,1000,0)",
                (VMID, A),
            )
            conn.execute(
                "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES (?,?, 'T2','',1000,1000,0)",
                (VMID, B),
            )
            for i, banned in enumerate(MAP_POOL[:-2]):
                conn.execute(
                    "INSERT INTO match_veto (match_id,steamid64,team,action,map,created_at) VALUES (?,?,?,?,?,?)",
                    (VMID, A if i % 2 == 0 else B, "T1" if i % 2 == 0 else "T2", "ban", banned, now + i),
                )
            conn.commit()

        hv = object.__new__(app.Handler)
        hv.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
        with db.connect() as conn:
            hv.match_veto_action(conn, A, VMID, {"map": MAP_POOL[-2]})
        # The push runs in a background thread; wait for the RCON command and event row.
        deadline = time.time() + 5
        pushed = None
        while time.time() < deadline:
            with db.connect() as conn:
                pushed = conn.execute(
                    "SELECT processed, payload FROM server_events WHERE match_id=? AND kind='match_start'", (VMID,)
                ).fetchone()
            if pushed:
                break
            time.sleep(0.1)
        print("rcon commands:", fake.commands, "event:", dict(pushed) if pushed else None)
        assert fake.commands == ["css_queued_match " + VMID], fake.commands
        assert pushed and pushed["processed"] == 1, dict(pushed) if pushed else None
        print("rcon payload:", json.loads(pushed["payload"]))
        with db.connect() as conn:
            row = conn.execute("SELECT state, map, server_id, server_addr, t_start_team FROM matches WHERE id=?", (VMID,)).fetchone()
            print("veto finish:", dict(row))
            assert row["state"] == "active" and row["map"] == MAP_POOL[-2]
            assert row["t_start_team"] == "T1"
            assert row["server_id"] == "srv1" and row["server_addr"] == fake.addr
            pick_row = conn.execute(
                "SELECT action, team, map FROM match_veto WHERE match_id=? ORDER BY id DESC LIMIT 1", (VMID,)
            ).fetchone()
            assert pick_row["action"] == "pick" and pick_row["team"] == "T1" and pick_row["map"] == MAP_POOL[-2]

            # 6a. A veto cannot finish into an unhostable active match: with no
            # online server in the region the final map pick is refused and rolled back.
            NMID = "cs2noserver"
            conn.execute(
                "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at) VALUES (?,?,?,?,?,'veto',?)",
                (NMID, "EU", "solo", "", "", now),
            )
            for sid_, team_ in ((A, "T1"), (B, "T2")):
                conn.execute(
                    "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES (?,?,?,'',1000,1000,0)",
                    (NMID, sid_, team_),
                )
            for i, banned in enumerate(MAP_POOL[:-2]):
                conn.execute(
                    "INSERT INTO match_veto (match_id,steamid64,team,action,map,created_at) VALUES (?,?,?,?,?,?)",
                    (NMID, A if i % 2 == 0 else B, "T1" if i % 2 == 0 else "T2", "ban", banned, now + i),
                )
            conn.commit()
            captured.clear()
            hv.match_veto_action(conn, A, NMID, {"map": MAP_POOL[-2]})
            print("veto without server:", captured["status"], captured["obj"].get("error"))
            assert captured["status"] == 409 and captured["obj"].get("serverReady") is False
            nrow = conn.execute("SELECT state, server_id, server_addr FROM matches WHERE id=?", (NMID,)).fetchone()
            nacts = conn.execute("SELECT COUNT(*) FROM match_veto WHERE match_id=?", (NMID,)).fetchone()[0]
            assert nrow["state"] == "veto" and nrow["server_id"] == "" and nacts == 8, (dict(nrow), nacts)

            # 6. A pending active match is pushed by the retry loop, once.
            RMID = "cs2retry"
            conn.execute(
                "INSERT INTO matches (id,region,mode,pair_key,map,state,server_id,server_addr,created_at) "
                "VALUES (?,?,?,?,?,'active','srv1',?,?)",
                (RMID, "NA", "solo", "", "Nuke", fake.addr, now),
            )
            conn.commit()
            fake.commands.clear()
            sent = cs2_rcon.push_pending(conn)
            print("push pending:", sent, fake.commands)
            assert sent == 1 and fake.commands == ["css_queued_match " + RMID]
            assert cs2_rcon.push_pending(conn) == 0
            ev = conn.execute(
                "SELECT processed FROM server_events WHERE match_id=? AND kind='match_start'", (RMID,)
            ).fetchone()
            assert ev and ev["processed"] == 1

            # 6b. rcon_addr sends RCON to loopback while players connect to the public address.
            conn.execute(
                "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
                "VALUES ('srv2','Home NA','NA','manual','','203.0.113.10:27015',?,?,'online',1,?,?)",
                (fake.addr, "steam://connect/203.0.113.10:27015", now, now),
            )
            LMID = "cs2localrcon"
            conn.execute(
                "INSERT INTO matches (id,region,mode,pair_key,map,state,server_id,server_addr,created_at) "
                "VALUES (?,?,?,?,?,'active','srv2',?,?)",
                (LMID, "NA", "solo", "", "Mirage", "203.0.113.10:27015", now),
            )
            conn.commit()
            fake.commands.clear()
            ok_local = cs2_rcon.push_match_start(LMID)
            ev_local = conn.execute(
                "SELECT processed, payload FROM server_events WHERE match_id=? AND kind='match_start'", (LMID,)
            ).fetchone()
            print("local rcon_addr:", ok_local, fake.commands, json.loads(ev_local["payload"]) if ev_local else None)
            assert ok_local is True and fake.commands == ["css_queued_match " + LMID]
            assert ev_local and ev_local["processed"] == 1
            assert json.loads(ev_local["payload"])["addr"] == fake.addr

            # 7. A wrong RCON password is logged as an error and never sends a command.
            BMID = "cs2badrcon"
            conn.execute(
                "INSERT INTO matches (id,region,mode,pair_key,map,state,server_id,server_addr,created_at) "
                "VALUES (?,?,?,?,?,'active','srv1',?,?)",
                (BMID, "NA", "solo", "", "Inferno", fake.addr, now),
            )
            conn.commit()
            fake.commands.clear()
            app.CFG["CS2_RCON_PASSWORD"] = "wrong-password"
            ok = cs2_rcon.push_match_start(BMID)
            ev = conn.execute(
                "SELECT processed, payload FROM server_events WHERE match_id=? AND kind='match_start'", (BMID,)
            ).fetchone()
            print("bad rcon password:", ok, dict(ev) if ev else None, fake.commands)
            assert ok is False and not fake.commands
            assert ev and ev["processed"] == 0 and "authentication" in ev["payload"]
    finally:
        fake.close()
        if saved_rcon is None:
            app.CFG.pop("CS2_RCON_PASSWORD", None)
        else:
            app.CFG["CS2_RCON_PASSWORD"] = saved_rcon
finally:
    if saved_key is None:
        app.CFG.pop("SERVER_API_KEY", None)
    else:
        app.CFG["SERVER_API_KEY"] = saved_key

# 8. Self-hosted plugin covers the 10-map pool and enforces the picker's T side.
plugin_src = (ROOT / "cs2-plugin" / "QueuedReporter" / "QueuedReporter.cs").read_text(encoding="utf-8")
for needle in (
    '["Cache"] = "de_cache"', '["Cobblestone"] = "de_cbble"',
    'tStartTeam', 'DesiredSide', 'CsTeam.Terrorist', 'CsTeam.CounterTerrorist', 'p.ChangeTeam',
):
    assert needle in plugin_src, "QueuedReporter.cs missing " + needle
print("plugin maps + team/side enforcement: ok")

print("CS2 PLUGIN TEST: ALL PASS")
