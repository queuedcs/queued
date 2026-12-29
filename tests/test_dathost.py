"""DatHost pay-as-you-go Match API integration test (temp DB + local fake API).

Covers template + pool setup, Basic auth, duplicate/config/create-match payloads,
server-ready address handoff, webhook ingestion, match_ended stats + ELO + teardown,
cancellation, lobby release, unknown KAST/rating handling and orphan cleanup.
"""
import base64
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import config  # noqa: E402
import dathost  # noqa: E402
import db  # noqa: E402
import matchmaker  # noqa: E402
from config import MAP_POOL  # noqa: E402

TMP = Path("/tmp/qdathosttest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"

EMAIL = "owner@example.test"
PASSWORD = "test-dathost-password"
SERVER_KEY = "test-server-key"
SIDS = ["7656119800001" + f"{i:04d}" for i in range(10)]


def parse_multipart(headers, body: bytes) -> dict:
    ctype = headers.get("Content-Type", "")
    m = re.search(r"boundary=(.+)", ctype)
    if not m:
        return {}
    boundary = m.group(1).strip('"').encode()
    out = {}
    for part in body.split(b"--" + boundary):
        if b"Content-Disposition" not in part:
            continue
        head, _, val = part.partition(b"\r\n\r\n")
        nm = re.search(rb'name="([^"]+)"', head)
        if nm:
            out[nm.group(1).decode()] = val.rstrip(b"\r\n").decode("utf-8", "replace")
    return out


class FakeDatHost:
    def __init__(self):
        self.lock = threading.Lock()
        self.servers = {}
        self.matches = {}
        self.seq = 0
        self.requests = []
        self.duplicate_payloads = []
        self.update_payloads = []
        self.create_match_payloads = []
        self.deleted = []
        self.template_id = ""

    def _id(self, prefix: str) -> str:
        self.seq += 1
        return f"{prefix}{self.seq}"

    def make_server(self, **kw) -> dict:
        s = {
            "id": self._id("srv"), "game": "cs2", "name": "server", "location": "dallas",
            "on": False, "booting": False, "deletion_protection": False, "autostop": False,
            "autostop_minutes": 0, "user_data": "", "ip": "203.0.113.10",
            "raw_ip": "203.0.113.10", "ports": {"game": 27015, "gotv": 27020, "gotv_secondary": 0},
            "cost_per_hour": 0.33, "cost_per_month": 9.9, "created_at": int(time.time()),
            "match_id": "", "cs2_settings": {},
        }
        s.update(kw)
        self.servers[s["id"]] = s
        return s

    def server_public(self, s: dict) -> dict:
        return {k: v for k, v in s.items() if k != "cs2_settings"} | {"cs2_settings": dict(s.get("cs2_settings") or {})}

    def match_public(self, m: dict) -> dict:
        return json.loads(json.dumps(m))

    def mark_ready(self, mid: str):
        with self.lock:
            m = self.matches[mid]
            s = self.servers[m["game_server_id"]]
            s["on"] = True
            s["booting"] = False
            m["events"].append({"event": "server_ready_for_players", "timestamp": int(time.time())})

    def finish(self, mid: str, score1: int, score2: int, stats: dict, rounds: int = 22):
        with self.lock:
            m = self.matches[mid]
            m["team1"]["stats"]["score"] = score1
            m["team2"]["stats"]["score"] = score2
            m["rounds_played"] = rounds
            for p in m["players"]:
                st = p["stats"]
                st.update(stats.get(p["steam_id_64"], {}))
            m["finished"] = True
            m["events"].append({"event": "round_end", "timestamp": int(time.time()),
                                "payload": {"team1_score": score1, "team2_score": score2}})
            m["events"].append({"event": "match_ended", "timestamp": int(time.time())})

    def cancel(self, mid: str, reason: str):
        with self.lock:
            m = self.matches[mid]
            m["cancel_reason"] = reason
            m["finished"] = True
            m["events"].append({"event": "match_canceled", "timestamp": int(time.time())})

    def get_match(self, mid: str) -> dict:
        with self.lock:
            return json.loads(json.dumps(self.matches[mid]))


def make_handler(fake: FakeDatHost):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _send(self, obj, status=200):
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_text(self, text, status=200):
            raw = str(text).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/plain;charset=UTF-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _auth_ok(self) -> bool:
            want = "Basic " + base64.b64encode((EMAIL + ":" + PASSWORD).encode()).decode()
            return self.headers.get("Authorization", "") == want

        def _body(self) -> bytes:
            try:
                n = int(self.headers.get("Content-Length", "0") or 0)
            except ValueError:
                n = 0
            return self.rfile.read(n) if n > 0 else b""

        def _handle(self, method: str):
            path = self.path.split("?", 1)[0]
            if not path.startswith("/api/0.1/"):
                self._send({"error": "not found"}, 404)
                return
            rel = path[len("/api/0.1"):]
            raw = self._body()
            with fake.lock:
                fake.requests.append((method, rel, raw[:200]))
                if not self._auth_ok():
                    self._send({"error": "invalid credentials"}, 401)
                    return
                if rel == "/account" and method == "GET":
                    self._send({"id": "acct1", "email": EMAIL, "credits": 9.5})
                    return
                if rel == "/game-servers" and method == "GET":
                    self._send([fake.server_public(s) for s in fake.servers.values()])
                    return
                if rel == "/game-servers" and method == "POST":
                    fields = parse_multipart(self.headers, raw)
                    if fields.get("game") != "cs2":
                        self._send({"error": "game required"}, 400)
                        return
                    # Live DatHost returns HTTP 200 text/plain for this validation error.
                    if not fields.get("cs2_settings.rcon"):
                        self._send_text("cs2_settings.rcon needs to be set")
                        return
                    s = fake.make_server(
                        id=fake._id("tmpl"), game=fields["game"], name=fields.get("name", ""),
                        location=fields.get("location", "dallas"),
                        deletion_protection=(fields.get("deletion_protection") == "true"),
                        user_data=fields.get("user_data", ""), autostop=(fields.get("autostop") == "true"),
                        cost_per_hour=0.0, cost_per_month=0.0,
                    )
                    fake.template_id = s["id"]
                    self._send(fake.server_public(s))
                    return
                mdup = re.fullmatch(r"/game-servers/([^/]+)/duplicate", rel)
                if mdup and method == "POST":
                    tid = mdup.group(1)
                    t = fake.servers.get(tid)
                    if not t:
                        self._send({"error": "template not found"}, 404)
                        return
                    fields = parse_multipart(self.headers, raw)
                    fake.duplicate_payloads.append({"template": tid, "fields": fields})
                    s = fake.make_server(
                        # Simulate DatHost copying template protections/user_data; our config PUT must overwrite them.
                        id=fake._id("dup"), game=t["game"], name=t["name"], location=fields.get("location", t["location"]),
                        deletion_protection=True, user_data=t.get("user_data", ""),
                        ip="203.0.113.50", raw_ip="203.0.113.50",
                        ports={"game": 27015 + len([x for x in fake.servers.values() if x["id"].startswith("dup")]),
                               "gotv": 27020, "gotv_secondary": 0},
                        cost_per_hour=0.33, cost_per_month=9.9, on=False, booting=False,
                    )
                    self._send(fake.server_public(s))
                    return
                mstop = re.fullmatch(r"/game-servers/([^/]+)/stop", rel)
                if mstop and method == "POST":
                    s = fake.servers.get(mstop.group(1))
                    if not s:
                        self._send({"error": "not found"}, 404)
                        return
                    s["on"] = False
                    s["booting"] = False
                    self._send({})
                    return
                msync = re.fullmatch(r"/game-servers/([^/]+)/sync-files", rel)
                if msync and method == "POST":
                    self._send({})
                    return
                mitem = re.fullmatch(r"/game-servers/([^/]+)", rel)
                if mitem and method == "GET":
                    s = fake.servers.get(mitem.group(1))
                    self._send(fake.server_public(s) if s else {"error": "not found"}, 200 if s else 404)
                    return
                if mitem and method == "PUT":
                    s = fake.servers.get(mitem.group(1))
                    if not s:
                        self._send({"error": "not found"}, 404)
                        return
                    fields = parse_multipart(self.headers, raw)
                    fake.update_payloads.append({"id": s["id"], "fields": fields})
                    if "deletion_protection" in fields:
                        s["deletion_protection"] = fields["deletion_protection"] == "true"
                    if "user_data" in fields:
                        s["user_data"] = fields["user_data"]
                    if "name" in fields:
                        s["name"] = fields["name"]
                    if "autostop" in fields:
                        s["autostop"] = fields["autostop"] == "true"
                    if "autostop_minutes" in fields:
                        try:
                            s["autostop_minutes"] = int(fields["autostop_minutes"])
                        except ValueError:
                            pass
                    for k, v in fields.items():
                        if k.startswith("cs2_settings."):
                            s["cs2_settings"][k.split(".", 1)[1]] = v
                    self._send({})
                    return
                if mitem and method == "DELETE":
                    sid = mitem.group(1)
                    s = fake.servers.get(sid)
                    if not s:
                        self._send({"error": "not found"}, 404)
                        return
                    if s.get("user_data") == "queued:template" or s["id"] == fake.template_id:
                        self._send({"error": "deletion protection"}, 400)
                        return
                    del fake.servers[sid]
                    fake.deleted.append(sid)
                    self._send({})
                    return
                if rel == "/cs2-matches" and method == "POST":
                    payload = json.loads(raw.decode("utf-8"))
                    fake.create_match_payloads.append(payload)
                    gs = fake.servers.get(payload.get("game_server_id", ""))
                    if not gs:
                        self._send({"error": "game server not found"}, 404)
                        return
                    mid = fake._id("match")
                    zero = {"kills": 0, "assists": 0, "deaths": 0, "mvps": 0, "score": 0, "2ks": 0, "3ks": 0,
                            "4ks": 0, "5ks": 0, "kills_with_headshot": 0, "kills_with_pistol": 0,
                            "kills_with_sniper": 0, "damage_dealt": 0, "entry_attempts": 0,
                            "entry_successes": 0, "flashes_thrown": 0, "flashes_successful": 0,
                            "flashes_enemies_blinded": 0, "utility_thrown": 0, "utility_damage": 0,
                            "1vX_attempts": 0, "1vX_wins": 0}
                    m = {
                        "id": mid, "game_server_id": gs["id"],
                        "team1": {"name": payload.get("team1", {}).get("name", ""), "flag": "", "stats": {"score": 0}},
                        "team2": {"name": payload.get("team2", {}).get("name", ""), "flag": "", "stats": {"score": 0}},
                        "players": [{
                            "match_id": mid, "steam_id_64": p["steam_id_64"], "team": p["team"],
                            "nickname_override": p.get("nickname_override", ""), "connected": False,
                            "kicked": False, "stats": dict(zero),
                        } for p in payload.get("players", [])],
                        "settings": payload.get("settings", {}),
                        "webhooks": payload.get("webhooks", {}),
                        "rounds_played": 0, "finished": False, "cancel_reason": None,
                        "events": [{"event": "booting_server", "timestamp": int(time.time())}],
                    }
                    fake.matches[mid] = m
                    gs["on"] = True
                    gs["booting"] = True
                    gs["match_id"] = mid
                    self._send(fake.match_public(m))
                    return
                mmatch = re.fullmatch(r"/cs2-matches/([^/]+)/cancel", rel)
                if mmatch and method == "POST":
                    m = fake.matches.get(mmatch.group(1))
                    if not m:
                        self._send({"error": "not found"}, 404)
                        return
                    m["cancel_reason"] = m.get("cancel_reason") or "USER_API_CANCEL"
                    m["finished"] = True
                    m["events"].append({"event": "match_canceled", "timestamp": int(time.time())})
                    self._send({})
                    return
                mmatch = re.fullmatch(r"/cs2-matches/([^/]+)", rel)
                if mmatch and method == "GET":
                    m = fake.matches.get(mmatch.group(1))
                    self._send(fake.match_public(m) if m else {"error": "not found"}, 200 if m else 404)
                    return
            self._send({"error": "not found"}, 404)

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_PUT(self):
            self._handle("PUT")

        def do_DELETE(self):
            self._handle("DELETE")

    return Handler


fake = FakeDatHost()
httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(fake))
port = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()

SAVED = {k: config.CFG.get(k) for k in (
    "DATHOST_EMAIL", "DATHOST_PASSWORD", "DATHOST_API_BASE", "PUBLIC_BASE", "SERVER_API_KEY",
    "DATHOST_LOCATION_NA", "DATHOST_LOCATION_EU", "DATHOST_LOCATION_ASIA", "DATHOST_SLOTS",
    "DATHOST_POOL_MAX_MATCHES", "DATHOST_AUTOSTOP_MINUTES",
)}
config.CFG.update({
    "DATHOST_EMAIL": EMAIL, "DATHOST_PASSWORD": PASSWORD,
    "DATHOST_API_BASE": f"http://127.0.0.1:{port}/api/0.1",
    "PUBLIC_BASE": "https://queued.test", "SERVER_API_KEY": SERVER_KEY,
    "DATHOST_LOCATION_NA": "miami", "DATHOST_LOCATION_EU": "dusseldorf",
    "DATHOST_LOCATION_ASIA": "singapore", "DATHOST_SLOTS": "11",
    "DATHOST_POOL_MAX_MATCHES": "25", "DATHOST_AUTOSTOP_MINUTES": "15",
})

try:
    # 1. Hidden-prompt credential helper saves without echoing the password.
    secrets_path = TMP / "secrets.json"
    helper = str(ROOT / "owner" / "set_dathost.py")
    res = subprocess.run(
        [sys.executable, helper, "--email", EMAIL, "--secrets", str(secrets_path), "--no-verify"],
        input=PASSWORD + "\n", capture_output=True, text=True,
    )
    assert res.returncode == 0, res.stderr
    saved = json.loads(secrets_path.read_text(encoding="utf-8"))
    assert saved["DATHOST_EMAIL"] == EMAIL and saved["DATHOST_PASSWORD"] == PASSWORD
    assert PASSWORD not in res.stdout and PASSWORD not in res.stderr
    assert oct(secrets_path.stat().st_mode & 0o777) == "0o600"
    res_bad = subprocess.run(
        [sys.executable, helper, "--email", "bad", "--secrets", str(secrets_path), "--no-verify"],
        input="\n", capture_output=True, text=True,
    )
    assert res_bad.returncode == 1
    print("set_dathost helper: ok")

    # 2. API credentials + account check (Basic auth).
    acct = dathost.account_info()
    assert acct["email"] == EMAIL and acct["credits"] == 9.5
    saved_bad = config.CFG["DATHOST_PASSWORD"]
    config.CFG["DATHOST_PASSWORD"] = "wrong"
    try:
        try:
            dathost.account_info()
            raise AssertionError("wrong password accepted")
        except dathost.DatHostError as exc:
            assert exc.status == 401
    finally:
        config.CFG["DATHOST_PASSWORD"] = saved_bad
    print("basic auth + account: ok")

    # 3. Setup helper: template (protected, stopped, synced) + three region pools.
    spec = importlib.util.spec_from_file_location("dathost_setup", ROOT / "owner" / "dathost_setup.py")
    setup_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup_mod)
    with db.connect() as conn:
        conn.executescript(db.SCHEMA)
        db.migrate(conn)
    # A plain-text HTTP 200 error must raise rather than look like an empty success.
    try:
        dathost.create_server({"game": "cs2", "name": "no-rcon"})
        raise AssertionError("expected plain-text DatHost error")
    except dathost.DatHostError as exc:
        assert exc.status == 200 and "rcon" in exc.message
    tid, created = setup_mod.ensure_template()
    assert created and tid == fake.template_id
    t = fake.servers[tid]
    assert t["game"] == "cs2" and t["deletion_protection"] is True and t["on"] is False
    assert t["user_data"] == "queued:template" and t["location"] == "miami"
    with db.connect() as conn:
        pools = setup_mod.upsert_pools(conn, tid)
        rows = {r["region"]: dict(r) for r in conn.execute(
            "SELECT id,region,provider,provider_ref,status,max_matches FROM servers WHERE provider='dathost'"
        ).fetchall()}
    assert set(rows) == {"NA", "EU", "ASIA"} and all(r["provider_ref"] == tid for r in rows.values())
    assert rows["NA"]["id"] == "dathost-na" and rows["NA"]["status"] == "online"
    # second run reuses the template
    tid2, created2 = setup_mod.ensure_template()
    assert tid2 == tid and created2 is False
    print("template + pool setup: ok", tid, sorted(rows))

    # 4. Seed 10 real test-fixture users (temp DB only) and form a solo match.
    now = db.now()
    with db.connect() as conn:
        for i, sid in enumerate(SIDS):
            conn.execute(
                "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region,elo,peak_elo) "
                "VALUES (?,?,?,?,?,?, 'NA', 1000, 1000)",
                (sid, i + 1, f"DHCODE{i:02d}", f"Player{i}", now, now),
            )
            conn.execute(
                "INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at,search_started_at) "
                "VALUES (?,?, 'NA','solo',?,'finding',?,?,?)",
                (f"L{i}", f"LOBBY{i}", sid, now, now, now),
            )
        conn.commit()
        made = matchmaker.form_matches(conn)
        assert len(made) == 1, made
        mid = made[0]
        mrow = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
        assert mrow["state"] == "accepting" and mrow["server_id"] == "dathost-na"
        for sid in SIDS:
            msg, st = matchmaker.accept_match(conn, mid, sid)
            assert st == 200, (msg, st)
        mrow = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
        assert mrow["state"] == "veto"
        # Eight bans pre-seeded (10-map pool -> last two); ninth action is T1's final map pick.
        for i, banned in enumerate(MAP_POOL[:-2]):
            team = "T1" if i % 2 == 0 else "T2"
            sid = next(s for s in SIDS if conn.execute(
                "SELECT team FROM match_players WHERE match_id=? AND steamid64=?", (mid, s)
            ).fetchone()["team"] == team)
            conn.execute(
                "INSERT INTO match_veto (match_id,steamid64,team,action,map,created_at) VALUES (?,?,?,?,?,?)",
                (mid, sid, team, "ban", banned, now + i),
            )
        conn.commit()
        h = app.Handler.__new__(app.Handler)
        cap = {}
        h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
        final_banner = conn.execute(
            "SELECT steamid64, team FROM match_players WHERE match_id=? AND team='T1' LIMIT 1", (mid,)
        ).fetchone()
        h.match_veto_action(conn, final_banner["steamid64"], mid, {"map": MAP_POOL[-2]})
        assert cap["status"] == 200 and cap["obj"].get("ok"), cap
        mrow = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
        assert mrow["state"] == "active" and mrow["provision_state"] == "queued"
        assert mrow["server_addr"] == "" and mrow["map"] == MAP_POOL[-2], dict(mrow)
        assert mrow["t_start_team"] == "T1", dict(mrow)
    print("veto finish queued DatHost provisioning:", mid, mrow["map"])

    # 5. Worker tick: duplicate -> configure -> create match.
    worked = dathost.tick()
    assert worked >= 1
    with db.connect() as conn:
        mrow = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
        team_by_sid = {r["steamid64"]: r["team"] for r in conn.execute(
            "SELECT steamid64, team FROM match_players WHERE match_id=?", (mid,)
        )}
    assert mrow["provision_state"] == "booting" and mrow["provider_server_id"].startswith("dup")
    assert mrow["provider_match_id"].startswith("match") and mrow["server_addr"] == ""
    dup_payload = fake.duplicate_payloads[-1]
    assert dup_payload["template"] == tid and dup_payload["fields"]["location"] == "miami"
    srv = fake.servers[mrow["provider_server_id"]]
    upd = [u for u in fake.update_payloads if u["id"] == srv["id"]][-1]["fields"]
    assert upd["deletion_protection"] == "false" and upd["user_data"] == "queued:" + mid
    assert upd["cs2_settings.slots"] == "11" and upd["cs2_settings.rcon"] and upd["autostop"] == "true"
    assert upd["cs2_settings.disable_bots"] == "true" and srv["deletion_protection"] is False
    cm_payload = fake.create_match_payloads[-1]
    assert cm_payload["game_server_id"] == srv["id"]
    assert len(cm_payload["players"]) == 10
    assert {p["team"] for p in cm_payload["players"]} == {"team1", "team2"}
    # DatHost team1 starts CT, team2 starts T. T1 picked the final map -> T1 must be team2 (T).
    for p in cm_payload["players"]:
        expected_slot = "team2" if team_by_sid[p["steam_id_64"]] == "T1" else "team1"
        assert p["team"] == expected_slot, (p, team_by_sid)
    assert cm_payload["team1"]["name"] == "Team T2" and cm_payload["team2"]["name"] == "Team T1"
    assert cm_payload["settings"]["map"] == dathost.MAP_IDS[MAP_POOL[-2]]
    wh = cm_payload["webhooks"]
    assert wh["event_url"] == "https://queued.test/api/server/event"
    assert wh["authorization_header"] == "Bearer " + SERVER_KEY
    assert "server_ready_for_players" in wh["enabled_events"] and "match_ended" in wh["enabled_events"]
    print("provision boot:", srv["id"], mrow["provider_match_id"], cm_payload["settings"]["map"])

    # 6. Booting stays without address until server_ready_for_players.
    dathost.tick()
    with db.connect() as conn:
        mrow = conn.execute("SELECT provision_state, server_addr FROM matches WHERE id=?", (mid,)).fetchone()
    assert mrow["provision_state"] == "booting" and mrow["server_addr"] == ""
    with db.connect() as conn:
        pm = conn.execute("SELECT provider_match_id FROM matches WHERE id=?", (mid,)).fetchone()["provider_match_id"]
    fake.mark_ready(pm)
    dathost.tick()
    with db.connect() as conn:
        mrow = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
    expected_addr = f"{srv['ip']}:{srv['ports']['game']}"
    assert mrow["provision_state"] == "ready" and mrow["server_addr"] == expected_addr, dict(mrow)
    assert mrow["connect_url"] == "steam://connect/" + expected_addr
    print("server ready address:", expected_addr)

    # 7. DatHost webhook reaches /api/server/event with the shared bearer key and is logged.
    wh_payload = fake.get_match(pm)
    wh_payload["event"] = "match_started"  # event-driven style extra field
    raw = json.dumps(wh_payload).encode("utf-8")
    hw = object.__new__(app.Handler)
    capw = {}
    hw.send_json = lambda obj, status=200, headers=None: capw.update(obj=obj, status=status)
    hw.headers = {"Authorization": "Bearer " + SERVER_KEY, "Content-Length": str(len(raw)), "Content-Type": "application/json"}

    class Body:
        def read(self, _n):
            return raw

    hw.rfile = Body()
    hw.server_event()
    assert capw["status"] == 200 and capw["obj"].get("ok") is True, capw
    with db.connect() as conn:
        ev = conn.execute("SELECT kind, match_id FROM server_events WHERE kind='dathost_webhook' ORDER BY id DESC LIMIT 1").fetchone()
        assert ev and ev["match_id"] == mid
    assert dathost.is_webhook(wh_payload) is True
    assert dathost.is_webhook({"matchId": "x", "event": "match_end", "players": []}) is False
    print("webhook ingestion: ok")

    # 8. match_ended: real stats mapped, ADR/HS% computed, KAST/rating marked unknown, ELO finalized, server deleted.
    stats = {}
    with db.connect() as conn:
        team_by_sid = {r["steamid64"]: r["team"] for r in conn.execute(
            "SELECT steamid64, team FROM match_players WHERE match_id=?", (mid,)
        )}
    for i, sid in enumerate(SIDS):
        team_side = team_by_sid[sid]
        if team_side == "T1":
            stats[sid] = {"kills": 20, "deaths": 10, "assists": 4, "kills_with_headshot": 10, "damage_dealt": 2200}
        else:
            stats[sid] = {"kills": 10, "deaths": 20, "assists": 2, "kills_with_headshot": 4, "damage_dealt": 1100}
    # Our T1 (the map picker) is DatHost team2 (T); T2 is team1 (CT). Give T1 the 13-9 win.
    fake.finish(pm, 9, 13, stats, rounds=22)
    dathost.tick()
    with db.connect() as conn:
        mrow = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
        assert mrow["state"] == "finished" and mrow["provision_state"] == "deleted", dict(mrow)
        assert mrow["ended_at"]
        results = {r["team"]: r["result"] for r in conn.execute("SELECT team, result FROM match_results WHERE match_id=?", (mid,))}
        assert results == {"T1": "W", "T2": "L"}, results
        t1_row = conn.execute(
            "SELECT mp.* FROM match_players mp WHERE match_id=? AND team='T1' LIMIT 1", (mid,)
        ).fetchone()
        t2_row = conn.execute(
            "SELECT mp.* FROM match_players mp WHERE match_id=? AND team='T2' LIMIT 1", (mid,)
        ).fetchone()
        assert t1_row["result"] == "W" and t1_row["kills"] == 20 and t1_row["deaths"] == 10
        assert t1_row["adr"] == round(2200 / 22, 1) and t1_row["hs_pct"] == 50.0
        assert t1_row["kast_known"] == 0 and t1_row["rating_known"] == 0 and t1_row["kast"] == 0 and t1_row["rating"] == 0
        assert t2_row["result"] == "L" and t2_row["adr"] == round(1100 / 22, 1)
        assert t1_row["confirmed"] == 1 and t2_row["confirmed"] == 1
        elo = {r["steamid64"]: r["elo"] for r in conn.execute("SELECT steamid64, elo FROM users")}
        assert all(elo[s] > 1000 for s in SIDS if s in {p["steamid64"] for p in conn.execute(
            "SELECT steamid64 FROM match_players WHERE match_id=? AND team='T1'", (mid,))})
        assert all(elo[s] < 1000 for s in SIDS if s not in {p["steamid64"] for p in conn.execute(
            "SELECT steamid64 FROM match_players WHERE match_id=? AND team='T1'", (mid,))})
        assert all(s["id"] != srv["id"] for s in fake.servers.values()) and tid in fake.servers
        assert any(e["kind"] == "dathost_deleted" and srv["id"] in e["payload"] for e in conn.execute(
            "SELECT kind, payload FROM server_events WHERE match_id=?", (mid,)))
        # Player profile: unknown KAST/rating never shown as fake zero averages, and known matches still average.
        ps = app.player_stats(conn, t1_row["steamid64"], "solo")
        assert ps["matches"] == 1 and ps["adr"] == t1_row["adr"] and ps["hs_pct"] == 50.0
        assert ps["kast"] is None and ps["rating"] is None and ps["kastKnown"] is False and ps["ratingKnown"] is False
        # Add a finished plugin-style match with known KAST/rating for the same player.
        conn.execute(
            "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at,ended_at) VALUES ('known1','NA','solo','','Nuke','finished',?,?)",
            (now, now),
        )
        conn.execute(
            """INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
               VALUES ('known1',?,'T1','W',1000,1018,18,12,3,80.0,55.0,72.5,1.10,1)""",
            (t1_row["steamid64"],),
        )
        conn.commit()
        ps2 = app.player_stats(conn, t1_row["steamid64"], "solo")
        assert ps2["matches"] == 2 and ps2["kastKnown"] and ps2["ratingKnown"]
        assert ps2["kast"] == 72.5 and ps2["rating"] == 1.10, ps2
    print("match_ended stats/ELO/teardown + unknown KAST handling: ok")

    # 9. Cancellation: MISSING_PLAYERS -> match cancelled, lobbies released, duplicate deleted, no ELO.
    with db.connect() as conn:
        elo_before = {r["steamid64"]: r["elo"] for r in conn.execute("SELECT steamid64, elo FROM users")}
        for i, sid in enumerate(SIDS):
            conn.execute(
                "INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at,search_started_at) "
                "VALUES (?,?, 'NA','solo',?,'finding',?,?,?)",
                (f"L2-{i}", f"LOBBY2-{i}", sid, now, now, now),
            )
        conn.commit()
        made2 = matchmaker.form_matches(conn)
        assert len(made2) == 1
        mid2 = made2[0]
        for sid in SIDS:
            matchmaker.accept_match(conn, mid2, sid)
        for i, banned in enumerate(MAP_POOL[:-2]):
            team = "T1" if i % 2 == 0 else "T2"
            sid = next(s for s in SIDS if conn.execute(
                "SELECT team FROM match_players WHERE match_id=? AND steamid64=?", (mid2, s)
            ).fetchone()["team"] == team)
            conn.execute(
                "INSERT INTO match_veto (match_id,steamid64,team,action,map,created_at) VALUES (?,?,?,?,?,?)",
                (mid2, sid, team, "ban", banned, now + i),
            )
        conn.commit()
        cap2 = {}
        h2 = app.Handler.__new__(app.Handler)
        h2.send_json = lambda obj, status=200, headers=None: cap2.update(obj=obj, status=status)
        final_banner2 = conn.execute(
            "SELECT steamid64, team FROM match_players WHERE match_id=? AND team='T1' LIMIT 1", (mid2,)
        ).fetchone()
        h2.match_veto_action(conn, final_banner2["steamid64"], mid2, {"map": MAP_POOL[-2]})
        assert cap2["status"] == 200, cap2
    dathost.tick()
    with db.connect() as conn:
        m2 = conn.execute("SELECT * FROM matches WHERE id=?", (mid2,)).fetchone()
    assert m2["provision_state"] == "booting" and m2["provider_server_id"]
    dup2 = m2["provider_server_id"]
    fake.cancel(m2["provider_match_id"], "MISSING_PLAYERS:76561198000010009")
    dathost.tick()
    with db.connect() as conn:
        m2 = conn.execute("SELECT * FROM matches WHERE id=?", (mid2,)).fetchone()
        assert m2["state"] == "cancelled" and m2["provision_state"] == "deleted", dict(m2)
        assert "MISSING_PLAYERS" in m2["cancel_reason"]
        lobbies = conn.execute("SELECT state, match_id, host_ready FROM lobbies WHERE id LIKE 'L2-%'").fetchall()
        assert len(lobbies) == 10 and all(r["state"] == "waiting" and r["match_id"] is None and r["host_ready"] == 0 for r in lobbies)
        elo_after = {r["steamid64"]: r["elo"] for r in conn.execute("SELECT steamid64, elo FROM users")}
        assert elo_after == elo_before
        assert all(s["id"] != dup2 for s in fake.servers.values())
        assert conn.execute("SELECT 1 FROM server_events WHERE match_id=? AND kind='dathost_canceled'", (mid2,)).fetchone()
    print("cancellation + lobby release + teardown: ok")

    # 10. Orphan sweep deletes stray Queued duplicates but never the template.
    with fake.lock:
        stray = fake.make_server(id="stray-dup", user_data="queued:unknownmatch", created_at=now - 3600, on=True)
        stray["booting"] = False
    dathost._last_orphan_sweep = 0.0
    dathost.tick()
    assert "stray-dup" not in fake.servers and tid in fake.servers
    print("orphan sweep: ok")

    # 11. Misconfiguration fails closed: no DatHost config -> no duplicate, match cancelled, lobbies released.
    config.CFG["DATHOST_PASSWORD"] = ""
    with db.connect() as conn:
        conn.execute("INSERT INTO matches (id,region,mode,pair_key,map,state,created_at,ended_at,server_id,provision_state,provision_updated_at) "
                     "VALUES ('nocfg','NA','solo','','Mirage','active',?,?,'dathost-na','queued',?)", (now, now, now))
        conn.execute("INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES ('nocfg',?,'T1','',1000,1000,0)", (SIDS[0],))
        conn.commit()
    before_dups = len(fake.duplicate_payloads)
    dathost.tick()
    with db.connect() as conn:
        row = conn.execute("SELECT state, provision_state, provision_error FROM matches WHERE id='nocfg'").fetchone()
        assert row["state"] == "cancelled" and row["provision_state"] == "deleted" and "not configured" in row["provision_error"]
    assert len(fake.duplicate_payloads) == before_dups
    config.CFG["DATHOST_PASSWORD"] = PASSWORD
    print("fail-closed without credentials: ok")

    print("DATHOST TEST: ALL PASS")
finally:
    httpd.shutdown()
    httpd.server_close()
    for k, v in SAVED.items():
        if v is None:
            config.CFG.pop(k, None)
        else:
            config.CFG[k] = v
