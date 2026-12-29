"""Smart server locations: DatHost catalog, browser ping storage, lowest-average-ping match selection."""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import config  # noqa: E402
import dathost  # noqa: E402
import db  # noqa: E402
import locations  # noqa: E402
import matchmaker  # noqa: E402

TMP = Path("/tmp/qlocationtest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# 1. Catalog: all DatHost CS2 locations mapped to physical cities/DNS and queue regions.
all_loc = locations.all_locations()
assert len(all_loc) == 37, len(all_loc)
assert len(locations.for_region("NA")) == 12
assert len(locations.for_region("EU")) == 17
assert len(locations.for_region("ASIA")) == 8
assert locations.label("dusseldorf") == "Frankfurt"
assert locations.label("bristol") == "London"
assert locations.label("strasbourg") == "Paris"
assert locations.get("new_york_city")["dns"] == "new-york-city.dathost.net"
assert locations.get("hong_kong")["dns"] == "hong-kong.dathost.net"
saved_na = config.CFG.get("DATHOST_LOCATION_NA")
config.CFG["DATHOST_LOCATION_NA"] = "dallas"
assert locations.default_location("NA") == "dallas"
assert dathost.location_for("NA") == "dallas"
print("location catalog + defaults: ok")

# 2. Static frontend / CSP / API wiring for real browser WebSocket pings.
ping_js = text("static/js/ping.js")
for needle in ("datPing", "datPong", "wss://", "/console-server/", "pingDathostLocations", "function median", "filter(Boolean)"):
    assert needle in ping_js, "ping.js missing " + needle
lobby_html = text("static/lobby.html")
for needle in ('src="/js/ping.js"', 'id="ping-test"', 'id="ping-status"', 'id="match-location"', "Auto (lowest avg ping)", "Test server ping"):
    assert needle in lobby_html, "lobby.html missing " + needle
lobby_js = text("static/js/lobby.js")
for needle in ("runPingTest", "Q.pingDathostLocations", "/api/pings", "/api/locations", "loadLocations", "Best: "):
    assert needle in lobby_js, "lobby.js missing " + needle
# Region switcher lock: ping test checks every region, locks the switcher to the best-ping region
# and shakes/flashes when a locked region is clicked.
assert "region: (loc && loc.region) || ''" in ping_js, "ping.js results should carry the location region"
for needle in ("QUEUE_REGIONS", "q-region-lock", "allowedRegion", "region-locked", "region-deny",
               "denyRegionSwitch", "changeRegionTo", "saveStoredRegionLock", "loadStoredRegionLock",
               "Queue region locked to ", "forEach(function (rg) {"):
    assert needle in lobby_js, "lobby.js missing region lock " + needle
css_location = text("static/css/app.css")
for needle in ("#region-seg button.region-locked", "#region-seg.region-deny", "#region-seg .region-deny-btn",
               "@keyframes regionDeny", "regionDeny .55s"):
    assert needle in css_location, "app.css missing region deny animation " + needle
print("ping test region lock + denied-switch shake wiring: ok")
app_py = text("app.py")
assert "wss://*.dathost.net" in app_py and "connect-src 'self' wss://*.dathost.net" in app_py
assert 'path == "/api/locations"' in app_py and 'path == "/api/pings"' in app_py
for needle in ("available_location_ids", "_team_slot_map", "dathost_location_fallback", "fallback_location"):
    assert needle in text("dathost.py"), "dathost.py missing " + needle
for needle in ("locationLabel", "t_start_team", "starts T side", "Server location"):
    assert needle in text("static/js/match.js"), "match.js missing " + needle
assert "lowest average ping" in text("static/how-it-works.html")
print("ping.js + Play UI + CSP + API wiring: ok")

with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)

    # 3. pick_location chooses the lowest average real ping across all 10 players.
    sids = [f"7656119800030{i:04d}" for i in range(10)]
    for i, sid in enumerate(sids):
        east = i < 5
        rows = {
            "chicago": 20 if east else 30,
            "dallas": 45 if east else 55,
            "new_york_city": 80 if east else 15,
            "los_angeles": 90 if east else 70,
        }
        for loc, ms in rows.items():
            conn.execute(
                "INSERT INTO user_pings (steamid64,region,location,ping_ms,updated_at) VALUES (?,?,?,?,?)",
                (sid, "NA", loc, ms, now),
            )
    conn.commit()
    chosen = matchmaker.pick_location(conn, "NA", sids)
    print("lowest average ping location:", chosen)
    assert chosen == "chicago", chosen

    # Coverage threshold: 4/10 samples is not enough -> region default; 5/10 -> selected.
    sids2 = [f"7656119800031{i:04d}" for i in range(10)]
    for sid in sids2[:4]:
        conn.execute("INSERT INTO user_pings (steamid64,region,location,ping_ms,updated_at) VALUES (?,?,?,?,?)",
                     (sid, "NA", "miami", 5, now))
    conn.commit()
    assert matchmaker.pick_location(conn, "NA", sids2) == "dallas"
    conn.execute("INSERT INTO user_pings (steamid64,region,location,ping_ms,updated_at) VALUES (?,?,?,?,?)",
                 (sids2[4], "NA", "miami", 5, now))
    conn.commit()
    assert matchmaker.pick_location(conn, "NA", sids2) == "miami"

    # Stale pings beyond TTL are ignored -> fallback default.
    conn.execute("UPDATE user_pings SET updated_at=? WHERE location='miami'", (now - matchmaker.PING_TTL - 5,))
    conn.commit()
    assert matchmaker.pick_location(conn, "NA", sids2) == "dallas"
    print("coverage threshold + stale TTL fallback: ok")

    # 4. Match formation stores the chosen DatHost location on the match.
    conn.execute("DELETE FROM user_pings")
    users = []
    for i in range(10):
        sid = f"7656119800032{i:04d}"
        users.append(sid)
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region,elo,peak_elo) "
            "VALUES (?,?,?,?,?,?, 'NA',?,?)",
            (sid, 100 + i, f"LOC{i:04d}", f"Loc{i}", now, now, 1000 + i * 5, 1000 + i * 5),
        )
        conn.execute(
            "INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at,search_started_at) "
            "VALUES (?,?, 'NA','solo',?,'finding',?,?,?)",
            (f"Lloc{i}", f"LLC{i}", sid, now, now, now),
        )
        conn.execute(
            "INSERT INTO user_pings (steamid64,region,location,ping_ms,updated_at) VALUES (?,?,?,?,?)",
            (sid, "NA", "chicago", 22 + i, now),
        )
    conn.execute(
        "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
        "VALUES ('srv-loc','Loc NA','NA','manual','','7.7.7.7:27015','','steam://connect/7.7.7.7:27015','online',5,?,?)",
        (now, now),
    )
    conn.commit()
    made = matchmaker.form_matches(conn)
    assert len(made) == 1, made
    mloc = conn.execute("SELECT location, region, t_start_team FROM matches WHERE id=?", (made[0],)).fetchone()
    print("formed match location:", dict(mloc))
    assert mloc["location"] == "chicago" and mloc["region"] == "NA" and mloc["t_start_team"] == ""

    # 5. Provision falls back to the region default when the chosen location cannot be duplicated.
    saved = {k: config.CFG.get(k) for k in ("DATHOST_EMAIL", "DATHOST_PASSWORD", "PUBLIC_BASE", "SERVER_API_KEY")}
    orig_dup, orig_prov = dathost.duplicate_server, dathost._provision_from_server
    try:
        config.CFG["DATHOST_EMAIL"] = "owner@example.test"
        config.CFG["DATHOST_PASSWORD"] = "pw"
        config.CFG["PUBLIC_BASE"] = "https://queued.test"
        config.CFG["SERVER_API_KEY"] = "server-key"
        conn.execute("UPDATE servers SET provider='dathost', provider_ref='tmpl-test' WHERE id='srv-loc'")
        conn.execute(
            "INSERT INTO matches (id,region,mode,map,state,server_id,location,provision_state,created_at) "
            "VALUES ('m-locfallback','NA','solo','Mirage','active','srv-loc','chicago','queued',?)", (now,)
        )
        conn.commit()
        calls = []
        dathost.duplicate_server = lambda tid, loc: (calls.append(loc) or ({} if loc == "chicago" else {"id": "dup-fallback"}))
        dathost._provision_from_server = lambda c, m, sid: calls.append("provision:" + sid)
        row = conn.execute(
            """SELECT m.*, s.provider AS srv_provider, s.provider_ref AS template_id
               FROM matches m LEFT JOIN servers s ON s.id=m.server_id WHERE m.id='m-locfallback'"""
        ).fetchone()
        dathost._provision(conn, dict(row))
        print("fallback calls:", calls)
        assert calls == ["chicago", "dallas", "provision:dup-fallback"], calls
        ev = conn.execute("SELECT kind FROM server_events WHERE match_id='m-locfallback' ORDER BY id").fetchall()
        assert any(e["kind"] == "dathost_location_fallback" for e in ev)
    finally:
        dathost.duplicate_server, dathost._provision_from_server = orig_dup, orig_prov
        for k, v in saved.items():
            if v is None:
                config.CFG.pop(k, None)
            else:
                config.CFG[k] = v
    print("DatHost duplicate location fallback: ok")

    # 6. save_pings validates, stores and replaces the player's region ping batch.
    h = object.__new__(app.Handler)
    cap = {}
    h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
    sid = sids[0]
    h.save_pings(conn, sid, {
        "region": "NA",
        "pings": [
            {"location": "chicago", "pingMs": 24},
            {"location": "dallas", "pingMs": 41.4},
            {"location": "paris", "pingMs": 10},
            {"location": "miami", "pingMs": 0},
            {"location": "tokyo", "pingMs": 900},
            "bad",
        ],
    })
    assert cap["status"] == 200 and cap["obj"]["count"] == 2, cap
    rows = {r["location"]: r["ping_ms"] for r in conn.execute(
        "SELECT location, ping_ms FROM user_pings WHERE steamid64=? AND region='NA'", (sid,)
    )}
    assert rows == {"chicago": 24, "dallas": 41}, rows
    cap.clear()
    h.save_pings(conn, sid, {"region": "NA", "pings": [{"location": "chicago", "pingMs": 19}]})
    assert cap["status"] == 200 and cap["obj"]["count"] == 1
    rows = [r["location"] for r in conn.execute(
        "SELECT location FROM user_pings WHERE steamid64=? AND region='NA'", (sid,)
    )]
    assert rows == ["chicago"], rows
    cap.clear()
    h.save_pings(conn, sid, {"region": "NA", "pings": [{"location": "paris", "pingMs": 10}]})
    assert cap["status"] == 400, cap
    cap.clear()
    h.save_pings(conn, sid, {"region": "XX", "pings": []})
    assert cap["status"] == 400, cap
    print("save_pings validation + replace: ok")

    # 7. /api/locations returns only DatHost-available locations, grouped by queue region.
    orig_avail = dathost.available_location_ids
    orig_cu = app.Handler.current_user
    try:
        dathost.available_location_ids = lambda force=False: {"dallas", "chicago", "miami", "tokyo"}
        app.Handler.current_user = lambda self, c: (None, "")
        hl = object.__new__(app.Handler)
        capl = {}
        hl.send_json = lambda obj, status=200, headers=None: capl.update(obj=obj, status=status)
        hl.client_address = ("127.0.0.1", 12345)
        hl.api_get("/api/locations", {})
        assert capl["status"] == 200, capl
        regs = capl["obj"]["regions"]
        assert [x["id"] for x in regs["NA"]] == ["dallas", "chicago", "miami"], regs["NA"]
        assert [x["id"] for x in regs["ASIA"]] == ["tokyo"], regs["ASIA"]
        assert regs["EU"] == [] and capl["obj"]["defaults"]["NA"] == "dallas"
    finally:
        dathost.available_location_ids = orig_avail
        app.Handler.current_user = orig_cu
    print("/api/locations available filtering: ok")

if saved_na is None:
    config.CFG.pop("DATHOST_LOCATION_NA", None)
else:
    config.CFG["DATHOST_LOCATION_NA"] = saved_na
print("LOCATION TEST: ALL PASS")
