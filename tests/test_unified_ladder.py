"""End-to-end integration audit of the ONE unified ladder:
results -> ELO deltas (solo ±35, duo-queued +20/-50) -> unified leaderboard, ranks,
season reward holders, profile stats (duo queue %), most-played duo partners,
ELO history, streak deltas and badges — with zero separate duo leaderboard."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import badges  # noqa: E402
import db  # noqa: E402
import match_admin  # noqa: E402
import match_elo  # noqa: E402
from db import rowdict  # noqa: E402

TMP = Path("/tmp/qunifiedladdertest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()

h = object.__new__(app.Handler)
h.current_user = lambda conn: (None, None)
h.headers = {}
h.client_address = ("127.0.0.1", 12345)
captured = {}
h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)


def api_get(path, q):
    captured.clear()
    h.api_get(path, q)
    return captured.get("status"), captured.get("obj")


def add_user(conn, n, name, region="NA", created=None):
    sid = f"7656119800600{n:04d}"
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,avatar,vanity,created_at,last_seen_at,region,elo,peak_elo) "
        "VALUES (?,?,?,?,?,?,?,?,?,1000,1000)",
        (sid, n, f"UNI{n:05d}", name, f"https://avatars.example/u{n}.png", name.lower(),
         created or (now - 5000 + n * 10), now, region),
    )
    return sid


def play(conn, mid, score_t1, score_t2):
    rows = conn.execute("SELECT steamid64, team FROM match_players WHERE match_id=?", (mid,)).fetchall()
    payload = [{"steamid64": r["steamid64"], "team": r["team"], "kills": 16, "deaths": 11, "assists": 3,
                "adr": 82.5, "hs_pct": 51.0, "kast": 73.0, "rating": 1.13} for r in rows]
    msg, st = h.apply_server_result(conn, mid, {"teams": {"T1": score_t1, "T2": score_t2}, "players": payload})
    assert st == 200 and msg == "applied", (mid, msg, st)
    assert conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()["state"] == "finished"


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    regions = ["NA", "EU", "NA", "ASIA", "NA", "EU", "NA", "ASIA", "NA", "EU", "NA", "NA"]
    names = ["Uno", "Dos", "Tres", "Cuatro", "Cinco", "Seis", "Siete", "Ocho", "Nueve", "Diez", "Once", "Doce"]
    U = [add_user(conn, i, names[i - 1], region=regions[i - 1]) for i in range(1, 13)]
    U1, U2, U3, U4, U5, U6, U7, U8, U9, U10, U11, U12 = U
    conn.commit()

    # Match A: mixed lobby. Duo pair U1:U2 on T1 (+20 each), solos U3/U4/U5 +35, T2 solos -35.
    midA = match_admin.create_manual_match(conn, [U1, U2, U3, U4, U5], [U6, U7, U8, U9, U10],
                                           mode="duo", pair_key=U2 + ":" + U1, state="active")
    assert match_elo.verify_registration(conn, midA) == []
    play(conn, midA, 16, 9)
    elo = {r["steamid64"]: r["elo"] for r in conn.execute("SELECT steamid64, elo FROM users")}
    print("after A:", {names[i]: elo[U[i]] for i in range(10)})
    assert elo[U1] == 1020 and elo[U2] == 1020, "duo pair winners +20 on their own ELO"
    assert elo[U3] == 1035 and elo[U4] == 1035 and elo[U5] == 1035
    assert all(elo[U[i]] == 965 for i in range(5, 10)), "solo losers -35"
    assert conn.execute("SELECT COUNT(*) FROM duo_pairs").fetchone()[0] == 0
    mpA = {r["steamid64"]: rowdict(r) for r in conn.execute("SELECT * FROM match_players WHERE match_id=?", (midA,))}
    assert mpA[U1]["elo_before"] == 1000 and mpA[U1]["elo_after"] == 1020 and mpA[U1]["elo_before"] != 1000 + 35
    assert mpA[U3]["elo_before"] == 1000 and mpA[U3]["elo_after"] == 1035

    # Match B: duo pair U1:U2 wins again (+20 each); U6 solo loses (-35).
    midB = match_admin.create_manual_match(conn, [U1, U2], [U6], mode="duo", pair_key=U1 + ":" + U2, state="active")
    play(conn, midB, 16, 7)
    # Match C: duo pair U1:U4 wins (+20 each); U7 solo loses (-35).
    midC = match_admin.create_manual_match(conn, [U1, U4], [U7], mode="duo", pair_key=U1 + ":" + U4, state="active")
    play(conn, midC, 16, 11)
    # Match D: solo match U4 + U8 beat U9 (solo +35 winners, -35 loser).
    midD = match_admin.create_manual_match(conn, [U4, U8], [U9], mode="solo", state="active")
    play(conn, midD, 16, 12)
    elo = {r["steamid64"]: r["elo"] for r in conn.execute("SELECT steamid64, elo FROM users")}
    expected_elo = {U1: 1060, U2: 1040, U3: 1035, U4: 1090, U5: 1035, U6: 930, U7: 930, U8: 1000, U9: 930, U10: 965, U11: 1000, U12: 1000}
    print("final ELO:", {names[i]: elo[U[i]] for i in range(12)})
    assert elo == expected_elo, elo
    assert conn.execute("SELECT COUNT(*) FROM duo_pairs").fetchone()[0] == 0, "never a separate duo-pair ladder"
    print("1. results -> ELO: solo ±35 and duo-queued +20/-50 both move the same users.elo: ok")

    # ---------- Unified leaderboard (ranking, match counts, rewards holders) ----------
    st, obj = api_get("/api/leaderboard", {"region": ["ALL"], "mode": ["solo"]})
    assert st == 200 and obj["mode"] == "all" and "pairs" not in obj
    # ELO Ranks panel counts: every real account (ranked or not) bucketed by current ELO tier 0..8.
    # U6, U7, U9 (930) and U10 (965) are below 1,000 -> Unranked; the other 8 sit at 1,000-1,090 -> Recruit.
    assert obj["rankCounts"] == [4, 8, 0, 0, 0, 0, 0, 0, 0], obj["rankCounts"]
    assert sum(obj["rankCounts"]) == conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    order = [U4, U1, U2, U3, U5, U8, U10, U6, U7, U9]
    got = [p["steamid64"] for p in obj["players"]]
    print("ladder order:", [(p["place"], p["display_name"], p["elo"], p["matches"], p["wins"], p["winrate"]) for p in obj["players"]])
    assert got == order, "ranked strictly by unified ELO (tie: matches desc, created_at asc)"
    by = {p["steamid64"]: p for p in obj["players"]}
    assert by[U4]["elo"] == 1090 and by[U4]["matches"] == 3 and by[U4]["wins"] == 3 and by[U4]["winrate"] == 100.0
    assert by[U1]["elo"] == 1060 and by[U1]["matches"] == 3 and by[U1]["wins"] == 3
    assert by[U6]["elo"] == 930 and by[U6]["matches"] == 2 and by[U6]["wins"] == 0
    assert by[U10]["elo"] == 965 and by[U10]["matches"] == 1
    assert U11 not in got and U12 not in got, "zero-match players stay off the ladder"
    # Reward catalog holders = current top 10 overall on the unified ladder (all 10 slots filled here).
    rewards = obj["rewards"]
    assert len(rewards) == 10
    assert [r["holder"]["steamid64"] for r in rewards] == order, "reward holders = unified top 10"
    assert [r["holder"]["place"] for r in rewards] == list(range(1, 11))
    for i, p in enumerate(obj["players"]):
        assert p["place"] == i + 1 and p["reward"] == rewards[i]["skin"], (p["display_name"], p["reward"])
    assert by[U4]["reward"] == "Survival Knife | Fade (Factory New)"
    assert by[U1]["reward"] == "Falchion Knife | Blue Steel (Field-Tested)"
    print("2. unified leaderboard order + match counts + season reward holders: ok")

    # Legacy mode param ignored; region views share the same overall reward holders.
    st, obj2 = api_get("/api/leaderboard", {"region": ["ALL"], "mode": ["duo"]})
    assert [p["steamid64"] for p in obj2["players"]] == order and [r["holder"]["steamid64"] for r in obj2["rewards"]] == order
    st, na = api_get("/api/leaderboard", {"region": ["NA"], "mode": ["solo"]})
    na_order = [p["steamid64"] for p in na["players"]]
    assert na_order == [U1, U3, U5, U7, U9], [names[U.index(x)] for x in na_order]
    assert all(p["region"] == "NA" for p in na["players"])
    assert na["rankCounts"] == obj["rankCounts"], "rank counts stay global regardless of the region table view"
    assert [r["holder"]["steamid64"] for r in na["rewards"]] == order, "NA view rewards still show overall top 10"
    print("3. single ladder: no solo/duo split; regional table + global reward holders: ok")

    # ---------- Profile stats, duo queue %, streak deltas, ladder place, badges ----------
    u4 = app.user_public(conn, U4)          # 2 solo wins + 1 duo win, mixed streak
    st4 = app.player_stats(conn, U4)        # default = all matches
    print("U4 stats:", {k: st4[k] for k in ("matches", "wins", "winrate", "duoMatches", "soloMatches", "duoPct", "streak", "streakDelta")})
    print("U4 profile:", {k: u4[k] for k in ("elo", "ladderPlace", "rankReward", "streak", "streakDelta")})
    assert st4["matches"] == 3 and st4["wins"] == 3 and st4["duoMatches"] == 1 and st4["soloMatches"] == 2
    assert st4["duoPct"] == 33.3, st4["duoPct"]
    assert st4["streak"] == 3 and st4["streakDelta"] == 90, (st4["streak"], st4["streakDelta"])  # +35 solo D, +20 duo C, +35 solo A
    assert {m["mode"] for m in st4["recent"]} == {"solo", "duo"}, "match history mixes queue types"
    assert [m["mode"] for m in st4["recent"]] == ["solo", "duo", "solo"]
    assert u4["ladderPlace"] == 1 and u4["rankReward"]["place"] == 1 and u4["rankReward"]["skin"] == rewards[0]["skin"]
    assert u4["streak"] == 3 and u4["streakDelta"] == 90
    u1 = app.user_public(conn, U1)          # 3 duo wins
    st1 = app.player_stats(conn, U1)
    assert st1["matches"] == 3 and st1["duoMatches"] == 3 and st1["soloMatches"] == 0 and st1["duoPct"] == 100.0
    assert st1["streak"] == 3 and st1["streakDelta"] == 60, (st1["streak"], st1["streakDelta"])  # 3 duo wins × +20
    assert u1["ladderPlace"] == 2 and u1["rankReward"]["place"] == 2
    assert u1["streak"] == 3 and u1["streakDelta"] == 60
    u6 = app.user_public(conn, U6)
    st6 = app.player_stats(conn, U6)
    assert st6["matches"] == 2 and st6["wins"] == 0 and st6["duoPct"] == 0 and st6["streak"] == -2 and st6["streakDelta"] == -70
    assert u6["rankReward"]["place"] == 8
    # Zero-match users: no place, no reward, no stats.
    u11 = app.user_public(conn, U11)
    assert u11["ladderPlace"] is None and u11["rankReward"] is None and app.player_stats(conn, U11)["matches"] == 0
    # ELO history includes solo + duo rows for the unified chart.
    hist4 = conn.execute("SELECT mode, pair_key, elo FROM elo_history WHERE steamid64=? ORDER BY elo", (U4,)).fetchall()
    assert [(r["mode"], r["elo"]) for r in hist4] == [("solo", 1035), ("duo", 1055), ("solo", 1090)], [dict(r) for r in hist4]
    assert hist4[1]["pair_key"] == ":".join(sorted([U1, U4]))
    hist1 = conn.execute("SELECT mode, elo FROM elo_history WHERE steamid64=? ORDER BY elo", (U1,)).fetchall()
    assert [(r["mode"], r["elo"]) for r in hist1] == [("duo", 1020), ("duo", 1040), ("duo", 1060)]
    print("4. profile stats + duo queue % + mixed streak deltas + ladder place/reward: ok")

    # Most played duo partners (user-specific, sorted by most duo games together).
    partners = app.duo_partnerships(conn, U1)
    print("U1 duo partners:", [(p["partner"]["display_name"], p["matches"], p["wins"], p["winrate"]) for p in partners])
    assert len(partners) == 2
    assert partners[0]["partner"]["steamid64"] == U2 and partners[0]["matches"] == 2 and partners[0]["wins"] == 2 and partners[0]["winrate"] == 100.0
    assert partners[1]["partner"]["steamid64"] == U4 and partners[1]["matches"] == 1 and partners[1]["wins"] == 1
    assert all("elo" not in p and "rank" not in p for p in partners)
    assert app.duo_partnerships(conn, U3) == [] and app.duo_partnerships(conn, U6) == []
    print("5. most played duo partners per user on profile (sorted, no duo ELO): ok")

    # Badges now count all confirmed matches (solo + duo).
    b1 = {b["id"]: b["earned"] for b in badges.compute_badges(conn, U1)}
    assert b1["first-match"] is True and b1["streak-3"] is True, b1  # 3 duo wins count
    b6 = {b["id"]: b["earned"] for b in badges.compute_badges(conn, U6)}
    assert b6["first-match"] is True and b6["streak-3"] is False
    b11 = {b["id"]: b["earned"] for b in badges.compute_badges(conn, U11)}
    assert b11["first-match"] is False
    print("6. badges include solo and duo-queued matches: ok")
    conn.commit()

# ---------- Static product wiring ----------
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


app_js = text("static/js/app.js")
assert "['/leaderboard', 'Leaderboard']" in app_js and "['/leaderboard', 'Leaderboards']" not in app_js
assert '<a href="/leaderboard">Leaderboard</a>' in app_js and ">Leaderboards</a>" not in app_js
lb_html = text("static/leaderboard.html")
assert 'id="mode-seg"' not in lb_html and "data-m=" not in lb_html, "Solo/Duo toggle still in leaderboard page"
assert ">Leaderboard</h1>" in lb_html
assert "CS2 rankings use confirmed Queued matches only" not in lb_html, "removed leaderboard footer paragraph still present"
lb_js = text("static/js/leaderboard.js")
assert "mode-seg" not in lb_js and "mode === 'duo'" not in lb_js and "d.pairs" not in lb_js and "Duo ELO" not in lb_js
assert "?mode=" not in lb_js and "region=' + region" in lb_js
profile_js = text("static/js/profile.js")
for needle in ("Duo queue games", "duo-share", "st.duoPct", "st.duoMatches", "Most played duo partners", "Overall stats",
               "duo games together", "Match history"):
    assert needle in profile_js, "profile.js missing " + needle
for gone in ("Overall record", "Solo + duo-queued", "Rank #", "Ranked matches"):
    assert gone not in profile_js, "profile.js still has removed profile copy: " + gone
assert ".duo-share {" in text("static/css/app.css") and ".duo-share-head strong {" in text("static/css/app.css")
assert "Solo match history" not in profile_js and "Solo queue</h3>" not in profile_js and "duo ELO" not in profile_js
assert "Solo ELO" not in text("static/js/compare.js") and "Solo ELO" not in profile_js
print("7. UI wiring: singular Leaderboard tab, single ladder (no Solo/Duo toggle), profile duo % + duo partners: ok")
print("UNIFIED LADDER TEST: ALL PASS")
