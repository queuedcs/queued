"""Season rank rewards show the current top-10 overall solo players (All ladder) next to each item."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import db  # noqa: E402

TMP = Path("/tmp/qrewardholderstest")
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


def sid(n):
    return f"7656119800700{n:04d}"


def add_user(conn, n, name, elo, region="NA", avatar=None, created=None):
    s = sid(n)
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,avatar,created_at,last_seen_at,region,elo,peak_elo) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (s, n, f"RWD{n:05d}", name, avatar if avatar is not None else f"https://avatars.example/{n}.jpg",
         created or (now - 10000 + n), now, region, elo, elo),
    )
    return s


def add_solo_matches(conn, s, count, tag):
    for i in range(count):
        mid = f"{tag}-{s[-4:]}-{i}"
        ts = now - 5000 + i * 60
        conn.execute(
            "INSERT INTO matches (id,region,mode,map,state,created_at,ended_at) VALUES (?, 'NA','solo','Mirage','finished',?,?)",
            (mid, ts - 30, ts),
        )
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES (?,?,'T1','W',1000,1000,1)",
            (mid, s),
        )


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    # 12 ranked players (mixed regions) with varied ELO/matches, a zero-match high-ELO account, and one unranked-region case.
    p1 = add_user(conn, 1, "Alpha Ace", 2300, region="NA", avatar="https://avatars.example/a1.jpg", created=now - 900)
    p2 = add_user(conn, 2, "Bravo EU", 2200, region="EU", avatar="", created=now - 950)
    p3 = add_user(conn, 3, "Charlie Asia", 2200, region="ASIA", created=now - 940)  # same ELO as p2, more matches -> above p2
    rest = [add_user(conn, n, f"Player {n}", 2400 - n * 100, region="NA") for n in range(4, 13)]
    zero = add_user(conn, 99, "Never Played", 9999, region="NA")  # 0 confirmed finished solo matches -> never a holder
    add_solo_matches(conn, p1, 3, "rh")
    add_solo_matches(conn, p2, 1, "rh")
    add_solo_matches(conn, p3, 3, "rh")
    for s in rest:
        add_solo_matches(conn, s, 1, "rh")
    conn.commit()
    # Expected global All-solo order: p1, p3 (2200 + 3 matches), p2 (2200 + 1 match), then p4..p12.
    expected_top = [p1, p3, p2] + rest[:7]  # 10 holders
    expected_outside = rest[7:]  # p11, p12 -> places 11-12

    st, obj = api_get("/api/leaderboard", {"region": ["ALL"], "mode": ["solo"]})
    assert st == 200 and obj and obj["mode"] == "all"
    rewards, players = obj["rewards"], obj["players"]
    print("all-ladder order:", [(p["place"], p["display_name"], p["elo"], p["matches"]) for p in players[:4]])
    print("reward holders:", [(r["place"], r["holder"]["display_name"] if r["holder"] else None) for r in rewards])
    assert len(rewards) == 10 and len(players) == 12
    assert zero not in [p["steamid64"] for p in players], "0-match user must not appear on the ladder"
    assert [r["holder"]["steamid64"] for r in rewards] == expected_top, "holders must be the top 10 overall in ladder order"
    for i, rw in enumerate(rewards):
        hd = rw["holder"]
        assert hd["place"] == i + 1 and hd["steamid64"] == expected_top[i]
        assert hd["display_name"] and hd["avatar"] is not None and hd["rank"] and hd["rankColor"] and hd["rankTier"] == app.rank_index(hd["elo"])
        assert rw["skin"] == players[i]["reward"], "reward name on holder row must match the catalog item"
    assert rewards[1]["holder"]["display_name"] == "Charlie Asia" and rewards[2]["holder"]["display_name"] == "Bravo EU"
    assert all(p["reward"] == "" for p in players[10:]), "places 11-12 must not get a reward"
    assert expected_outside[0] not in [rw["holder"]["steamid64"] for rw in rewards if rw["holder"]]
    print("All-solo ladder: rewards carry the top-10 overall holders in order: ok")

    # Region-filtered views still show the global (All-ladder) holders in the rewards panel.
    st, obj = api_get("/api/leaderboard", {"region": ["NA"], "mode": ["solo"]})
    na_rewards = obj["rewards"]
    assert [r["holder"]["steamid64"] for r in na_rewards] == expected_top, "NA view should still show overall top-10 holders"
    assert all(p["region"] == "NA" for p in obj["players"])
    assert any(r["holder"] and r["holder"]["region"] == "EU" for r in na_rewards), "EU #2 holder (Bravo EU) still fills reward #3 on NA view"
    print("Region view rewards still use overall top 10: ok")

    # Dynamic: after an ELO change the reward holders update on the next request (no stored assignment).
    conn.execute("UPDATE users SET elo=2600 WHERE steamid64=?", (rest[7],))  # p11 jumps from #11 to #1, pushing p10 out
    conn.commit()
    st, obj = api_get("/api/leaderboard", {"region": ["ALL"], "mode": ["solo"]})
    live_rewards = obj["rewards"]
    assert live_rewards[0]["holder"]["steamid64"] == rest[7], "holder must update live after ELO change"
    new_top = [p["steamid64"] for p in obj["players"][:10]]
    assert [r["holder"]["steamid64"] for r in live_rewards] == new_top
    assert expected_top[-1] not in new_top, "previous #10 should drop out after p11 rises"
    print("holders refresh dynamically with ladder order: ok")

    # Fewer than 10 ranked players -> remaining slots are null (frontend renders Unclaimed).
    drop = rest[2:] + rest[1:2]  # remove matches for p6..p12 and p5; p1..p4 keep matches
    conn.execute("DELETE FROM match_players WHERE steamid64 IN ({})".format(",".join("?" for _ in drop)), drop)
    conn.commit()
    st, obj = api_get("/api/leaderboard", {"region": ["ALL"], "mode": ["solo"]})
    holders = [r["holder"] for r in obj["rewards"]]
    assert len(holders) == 10
    ranked_count = len(obj["players"])
    assert ranked_count == 4, ranked_count
    assert all(h is not None for h in holders[:ranked_count]) and all(h is None for h in holders[ranked_count:])
    assert obj["players"][0]["steamid64"] == p1
    print("empty slots stay null until filled (" + str(ranked_count) + " ranked): ok")

    # Unified ladder: legacy mode=duo query returns the same single ladder + rewards (no separate duo ladder).
    st, obj = api_get("/api/leaderboard", {"region": ["ALL"], "mode": ["duo"]})
    assert st == 200 and obj["mode"] == "all" and "pairs" not in obj and len(obj["rewards"]) == 10
    assert [r["holder"]["steamid64"] for r in obj["rewards"][:ranked_count]] == [p["steamid64"] for p in obj["players"]]
    assert all(r["holder"] is None for r in obj["rewards"][ranked_count:])
    conn.commit()

# Static wiring: API enrichment + shared frontend holder renderer on Home and Leaderboard reward rows.
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


app_py = text("app.py")
for needle in ("def top_elo_holders(conn, limit: int)", "ORDER BY u.elo DESC, matches DESC, u.created_at ASC, u.steamid64 ASC",
               "holders = top_elo_holders(conn, len(rewards))", 'rw["holder"] = holders[i] if i < len(holders) else None'):
    assert needle in app_py, "app.py missing reward holder wiring " + needle
app_js = text("static/js/app.js")
for needle in ("Q.rewardHolder = function (r)", "No ranked player holds this slot yet", "reward-holder-name", "reward-holder-initial"):
    assert needle in app_js, "app.js missing reward holder renderer " + needle
home_js = text("static/js/home.js")
for needle in ("Q.rewardHolder(r)", "renderRewards((data.rewards && data.rewards.length) ? data.rewards : list)", "function renderRewards(entries)"):
    assert needle in home_js, "home.js missing reward holders " + needle
lb_js = text("static/js/leaderboard.js")
for needle in ("Q.rewardHolder(r)", "Season rank rewards"):
    assert needle in lb_js, "leaderboard.js missing reward holders " + needle
assert "Top 10 overall on the unified ladder hold these rewards" not in lb_js, "removed rewards footnote still present"
css = text("static/css/app.css")
for needle in (".reward-holder {", ".reward-holder img {", ".reward-holder-name {", ".reward-holder.empty {"):
    assert needle in css, "app.css missing reward holder style " + needle
# Reward row redesign (home Top players & rewards + leaderboard Season rank rewards):
# aligned grid rows: #place | holder (left) | skin name + price (right-aligned column) | gun image far right.
for name, js in (("home.js", home_js), ("leaderboard.js", lb_js)):
    for needle in ("reward-row reward-list-row", "reward-weapon-info", "reward-skin", "reward-meta", "reward-price", "top-place"):
        assert needle in js, name + " missing reward row markup " + needle
    i_place = js.index('class="reward-place')
    i_holder = js.index("Q.rewardHolder(r)")
    i_info = js.index('class="reward-weapon-info"')
    i_img = js.index('class="reward-img"')
    assert i_place < i_holder < i_info < i_img, name + " reward row order must be: place, holder, skin/price info, gun image last (far right)"
    assert "(r.place === 1 ? ' top-place' : '')" in js, name + " #1 rank number should get the slightly bigger top-place style"
    assert "pill pill-muted\">' + Q.esc(r.value)" not in js, name + " price still uses the old pill container"
    assert "<span class=\"reward-price\">' + Q.esc(String(r.value).replace(/^~\\s*/, ''))" in js, name + " price should use reward-price with any leading ~ removed"
assert "reward-ladder" not in home_js and "Top ' + r.place + ' ladder" not in home_js, "home reward rows should not show the Top N ladder caption"
assert '"value": "~' not in text("config.py"), "reward price values should not carry a leading tilde"
assert "width: 150px; height: 104px;" in css, "skin reward images should be bigger (150x104)"
assert ".reward-row.reward-list-row {\n  display: grid; grid-template-columns: 46px minmax(120px, 220px) minmax(0, 1fr) 150px;" in css, "app.css missing aligned reward grid"
assert ".reward-list-row .reward-holder { justify-self: start; max-width: 100%; }" in css
assert ".reward-list-row .reward-weapon-info { justify-self: end; }" in css, "skin name + price column should be right-aligned"
assert ".reward-list-row .reward-img { justify-self: end; }" in css, "gun image should sit at the far right"
assert ".reward-place.top-place { font-size: 30px; }" in css and "font-size: 24px;" in css, "rank numbers bigger, #1 slightly bigger than the rest"
assert "font-size: 19px;" in css, "price badge text should be bigger"
assert ".reward-holder { margin-left: auto;" not in css and ".reward-weapon {" not in css, "old flex wrapper / auto-margin holder must be gone"
assert "grid-template-columns: 46px minmax(0, 1fr) 124px;" in css and "width: 124px; height: 86px;" in css, "app.css missing mobile reward grid"
import config
rw = config.rank_rewards()
assert len(rw) == 10, rw
assert [r["value"] for r in rw] == ["$150", "$145", "$140", "$135", "$130", "$125", "$120", "$115", "$110", "$100"], [r["value"] for r in rw]
assert [r["place"] for r in rw] == list(range(1, 11)), [r["place"] for r in rw]
assert all(("Knife" in r["skin"] or "Daggers" in r["skin"]) for r in rw), [r["skin"] for r in rw]
assert all(r["image"].startswith("/assets/rewards/knife-") for r in rw), [r["image"] for r in rw]
assert all((ROOT / "static" / r["image"].lstrip("/")).is_file() for r in rw), "missing knife reward image"
for gone in ("Glock-18", "Desert Eagle", "AK-47", "M4A4", "M4A1-S", "AWP |"):
    assert all(gone not in r["skin"] for r in rw), "gun reward still in catalog: " + gone
print("reward catalog: 10 knife rewards $150 to $100 with images: ok")
print("reward holder static wiring (API, app.js, home.js, leaderboard.js, css): ok")
print("REWARD HOLDERS TEST: ALL PASS")
