"""Map veto rules: 10-map pool, 8 alternating bans, final pick from last two, picker starts T side."""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402

TMP = Path("/tmp/qvetotest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


pool = config.MAP_POOL
assert len(pool) == 10 and "Cache" in pool and "Cobblestone" in pool, pool
assert "Cache" in app.MAP_POOL and "Cobblestone" in app.MAP_POOL

# Map photos for Cache + Cobblestone exist and are wired into owner/backdrops.json.
bd = json.loads((ROOT / "owner" / "backdrops.json").read_text(encoding="utf-8"))
by_city = {x["city"]: x for x in bd}
for city, img in (("Cache", "/assets/backdrops/cache-b.jpg"), ("Cobblestone", "/assets/backdrops/cobblestone-yard.jpg")):
    assert city in by_city and by_city[city]["image"] == img, (city, by_city.get(city))
    raw = (ROOT / "static" / img.lstrip("/")).read_bytes()
    assert raw[:2] == b"\xff\xd8" and len(raw) > 80000, (img, len(raw))
print("10-map pool + Cache/Cobblestone photos: ok")

# No knife-round references remain in active UI/content.
for rel in ("static/js/match.js", "static/lobby.html", "static/how-it-works.html", "static/index.html", "README.md", "ROADMAP.md"):
    body = text(rel)
    assert "knife" not in body.lower(), rel + " still mentions knife"
how = text("static/how-it-works.html")
for needle in ("ten-map pool", "last two", "T side", "Cache", "Cobblestone"):
    assert needle in how, "how-it-works missing " + needle
mjs = text("static/js/match.js")
for needle in ("v.phase === 'pick'", "picks the final map", "starts T side", "' picked <strong>'", "lastBan"):
    assert needle in mjs, "match.js missing " + needle
css = text("static/css/app.css")
assert "veto-map.picked" in css
# Home slideshow: rotates through every configured map-site backdrop with a fade and
# advances every 5s (paused while tab is hidden); Anubis keeps its chicken framing and
# Cache keeps its slight extra zoom. No captions.
home_js = text("static/js/home.js")
assert "hero-slide-cap" not in home_js, "home slideshow captions returned"
assert "hero-slide-anubis" in home_js and "anubis-temple.jpg" in home_js
assert "hero-slide-cache" in home_js and "cache-b" in home_js
assert "shots.map(function (b, i)" in home_js and "shots.length > 1" in home_js
assert "setInterval" in home_js and "}, 5000);" in home_js and "document.visibilityState === 'hidden'" in home_js
for needle in (
    ".hero-slide img { width:100%;height:100%;object-fit:cover;display:block;transform:scale(1.05);",
    ".hero-slide.hero-slide-cache img { transform:scale(1.14); }",
    ".hero-slide.hero-slide-anubis img { object-position:72% center; transform:scale(1.05) translateX(-1.5%); }",
    "@media (prefers-reduced-motion: reduce) { .hero-slide { transition: none; } }",
    ".hero { position: relative; padding: clamp(12px, 2vw, 26px) 0 52px; overflow: hidden; }",
    ".hero + .section { padding-top: 42px; }",
    ".hero-grid { display: grid; grid-template-columns: 1.05fr .95fr; gap: 40px; align-items: start; }",
    ".hero-slides { position:relative;min-height:460px;",
):
    assert needle in css, "app.css missing " + needle
ljs = text("static/js/lobby.js")
# Cache is back in the Play queue-screen backgrounds, with only a slight zoom on its scene.
assert "never in the Play scene slot" not in ljs and "b.city !== 'Cache'" not in ljs
assert "return !!b.image;" in ljs and "scene-cache" in ljs and "classList.toggle('scene-cache', isCache)" in ljs
assert ".stage.has-scene.scene-cache::before { transform: scale(1.05); }" in css
print("veto UI/content copy + home slideshow + play scene backgrounds (Cache slight zoom): ok")


def handler():
    h = object.__new__(app.Handler)
    cap = {}
    h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
    return h, cap


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    sids = []
    for i in range(10):
        sid = "7656119800010" + str(1000 + i)
        sids.append(sid)
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region,elo,peak_elo) "
            "VALUES (?,?,?,?,?,?, 'NA',?,?)",
            (sid, i + 1, f"VETO{i:02d}", f"V{i}", now, now, 1000 + (10 - i) * 20, 1000 + (10 - i) * 20),
        )
    conn.execute(
        "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
        "VALUES ('srv-veto','Veto NA','NA','manual','','6.6.6.6:27015','','steam://connect/6.6.6.6:27015','online',1,?,?)",
        (now, now),
    )
    conn.execute(
        "INSERT INTO matches (id,region,mode,pair_key,map,state,server_id,created_at) VALUES ('m-veto','NA','solo','','','veto','',?)",
        (now,),
    )
    for i, sid in enumerate(sids):
        team = "T1" if i < 5 else "T2"
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES ('m-veto',?,?,'',1000,1000,0)",
            (sid, team),
        )
    conn.commit()
    h, cap = handler()

    # 7 bans leaves 3 maps; still ban phase, T2's turn.
    for i, banned in enumerate(pool[:7]):
        conn.execute(
            "INSERT INTO match_veto (match_id,steamid64,team,action,map,created_at) VALUES ('m-veto',?,?, 'ban',?,?)",
            (sids[0] if i % 2 == 0 else sids[5], "T1" if i % 2 == 0 else "T2", banned, now + i),
        )
    conn.commit()
    v = app.veto_state(conn, "m-veto", sids[0])
    print("after 7 bans:", v["phase"], v["remaining"], v["turnTeam"], v["steps"])
    assert v["phase"] == "ban" and len(v["remaining"]) == 3 and v["turnTeam"] == "T2"
    assert not v["complete"] and v["step"] == 8 and v["steps"] == 9

    # 8th ban (T2 captain) leaves the last two maps and opens the final pick for T1.
    h.match_veto_action(conn, sids[5], "m-veto", {"map": pool[7]})
    assert cap["status"] == 200 and cap["obj"]["ok"] is True, cap
    v = app.veto_state(conn, "m-veto", sids[0])
    print("after 8 bans:", v["phase"], v["remaining"], v["turnTeam"], v["pickTeam"])
    assert v["phase"] == "pick" and v["remaining"] == [pool[8], pool[9]]
    assert v["turnTeam"] == "T1" and v["pickTeam"] == "T1" and v["yourTurn"] is True
    assert v["canAct"] is True and v["youAreCaptain"] is True
    v_noncap = app.veto_state(conn, "m-veto", sids[1])
    assert v_noncap["yourTurn"] is True and v_noncap["canAct"] is False and v_noncap["youAreCaptain"] is False
    assert not v["complete"] and v["selectedMap"] == ""
    assert conn.execute("SELECT state, map, t_start_team FROM matches WHERE id='m-veto'").fetchone()["state"] == "veto"

    # Wrong team and non-captain cannot pick.
    cap.clear()
    h.match_veto_action(conn, sids[5], "m-veto", {"map": pool[8]})
    assert cap["status"] == 403, cap
    cap.clear()
    h.match_veto_action(conn, sids[1], "m-veto", {"map": pool[8]})
    assert cap["status"] == 403 and "captain" in cap["obj"].get("error", ""), cap

    # T1 captain picks Cobblestone from the last two -> active, picker starts T side.
    cap.clear()
    h.match_veto_action(conn, sids[0], "m-veto", {"map": pool[9]})
    assert cap["status"] == 200 and cap["obj"]["ok"] is True, cap
    row = conn.execute("SELECT state, map, t_start_team, server_id, server_addr FROM matches WHERE id='m-veto'").fetchone()
    print("after final pick:", dict(row), "veto:", {k: cap["obj"]["veto"].get(k) for k in ("phase", "selectedMap", "complete", "startSideTeam")})
    assert row["state"] == "active" and row["map"] == pool[9] and row["t_start_team"] == "T1"
    assert row["server_id"] == "srv-veto" and row["server_addr"] == "6.6.6.6:27015"
    v = app.veto_state(conn, "m-veto", sids[0])
    assert v["complete"] and v["phase"] == "complete" and v["selectedMap"] == pool[9] and v["startSideTeam"] == "T1"
    acts = conn.execute("SELECT action, team, map FROM match_veto WHERE match_id='m-veto' ORDER BY id").fetchall()
    assert len(acts) == 9 and acts[-1]["action"] == "pick" and acts[-1]["map"] == pool[9]
    assert sum(1 for a in acts if a["action"] == "pick") == 1
    print("final pick from last two + T-side picker: ok")

    # No server available -> pick is refused and rolled back; veto stays open.
    conn.execute(
        "INSERT INTO matches (id,region,mode,pair_key,map,state,server_id,created_at) VALUES ('m-nosrv','EU','solo','','','veto','',?)",
        (now,),
    )
    for i, sid in enumerate(sids):
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES ('m-nosrv',?,?,'',1000,1000,0)",
            (sid, "T1" if i < 5 else "T2"),
        )
    for i, banned in enumerate(pool[:-2]):
        conn.execute(
            "INSERT INTO match_veto (match_id,steamid64,team,action,map,created_at) VALUES ('m-nosrv',?,?, 'ban',?,?)",
            (sids[0] if i % 2 == 0 else sids[5], "T1" if i % 2 == 0 else "T2", banned, now + i),
        )
    conn.commit()
    cap.clear()
    h.match_veto_action(conn, sids[0], "m-nosrv", {"map": pool[8]})
    assert cap["status"] == 409 and cap["obj"].get("serverReady") is False, cap
    nrow = conn.execute("SELECT state, map, t_start_team FROM matches WHERE id='m-nosrv'").fetchone()
    nacts = conn.execute("SELECT COUNT(*) FROM match_veto WHERE match_id='m-nosrv'").fetchone()[0]
    assert nrow["state"] == "veto" and nrow["map"] == "" and nrow["t_start_team"] == "" and nacts == 8
    print("pick refused without server: ok")

print("VETO TEST: ALL PASS")
