"""ELO rules: flat deltas (+35/-35 solo, +20/-50 duo), 8 rank designs per 1K up to 8K,
1,000 ELO queue window, and 3+ game win/loss streaks with ELO totals on profiles."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import badges  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import matchmaker  # noqa: E402
from db import rowdict  # noqa: E402

# ---------- 1. Constants + rank ladder (8 designs, one per 1,000 ELO up to 8,000) ----------
assert (config.ELO_START, config.ELO_FLOOR, config.ELO_RANGE) == (3500, 100, 1000)
assert config.rank_index(config.ELO_START) == 3 and config.rank_for(config.ELO_START)[0] == "Level 3"
assert (config.SOLO_WIN, config.SOLO_LOSS, config.DUO_WIN, config.DUO_LOSS) == (35, -35, 20, -50)
assert config.STREAK_MIN == 3 and config.RANK_STEP == 1000 and config.RANK_TIERS == 8
tiers = config.RANKS[1:]
assert len(tiers) == 8, len(tiers)
assert [t[0] for t in tiers] == [1000 * i for i in range(1, 9)], [t[0] for t in tiers]
assert [t[1] for t in tiers] == ["Level 1", "Level 2", "Level 3", "Level 4", "Level 5", "Level 6", "Level 7", "Level 8"]
# Colors are the former Tier 8-15 palette kept in order for the new Tier 1-8.
assert [t[2] for t in tiers] == ["#4898e6", "#3989d8", "#2f78c8", "#2567b0", "#1e5896", "#a07d38", "#c8a55e", "#efd48a"]
assert len({t[1] for t in tiers}) == 8, "rank names must be distinct"
assert len({t[2] for t in tiers}) == 8, "rank tint colours must be distinct"
assert config.rank_for(0)[0] == "Unranked" and config.rank_index(0) == 0
assert config.rank_for(999)[0] == "Unranked" and config.rank_index(999) == 0
for i, (threshold, label, color) in enumerate(tiers, 1):
    for elo in (threshold, threshold + 1, threshold + 999):
        assert config.rank_for(elo) == (label, color), (elo, config.rank_for(elo))
        assert config.rank_index(elo) == i, (elo, config.rank_index(elo))
    if i < 8:
        next_threshold = tiers[i][0]
        assert config.rank_for(next_threshold - 1)[0] == label
        assert config.rank_for(next_threshold)[0] == tiers[i][1]
assert config.rank_for(8000)[0] == "Level 8" and config.rank_index(8000) == 8
assert config.rank_for(99999)[0] == "Level 8" and config.rank_index(99999) == 8
ladder = config.rank_ladder()
assert len(ladder) == 9 and ladder[0]["tier"] == 0 and ladder[0]["threshold"] == 0
assert ladder[8] == {"tier": 8, "threshold": 8000, "name": "Level 8", "color": tiers[7][2]}
for mode, result, want in (("solo", "W", 35), ("solo", "L", -35), ("solo", "D", 0),
                           ("duo", "W", 20), ("duo", "L", -50), ("duo", "D", 0),
                           ("solo", "w", 35), ("duo", "l", -50)):
    assert config.elo_delta(mode, result) == want, (mode, result, config.elo_delta(mode, result))
print("rank designs 1K..8K + flat ELO constants: ok")

TMP = Path("/tmp/qelorulestest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()
QID = [0]


def add_user(conn, sid, name, elo=1000, peak=None, region="NA", show_stats=1, invited_by=""):
    QID[0] += 1
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,invited_by,display_name,created_at,last_seen_at,region,elo,peak_elo,show_stats) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (sid, QID[0], f"ELO{QID[0]:05d}", invited_by, name, now, now, region, elo,
         elo if peak is None else peak, show_stats),
    )
    return sid


def finalize_solo(conn, h, mid, winners, losers, res_w="W", res_l="L"):
    conn.execute("INSERT INTO matches (id,region,mode,map,state,created_at,ended_at) VALUES (?, 'NA','solo','Mirage','active',?,0)", (mid, now))
    for sid in winners:
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES (?,?,'T1',?,0,0,1)",
            (mid, sid, res_w),
        )
    for sid in losers:
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES (?,?,'T2',?,0,0,1)",
            (mid, sid, res_l),
        )
    conn.execute("INSERT INTO match_results (match_id,team,result,reported_by,created_at) VALUES (?, 'T1', ?, 'server', ?)", (mid, res_w, now))
    conn.execute("INSERT INTO match_results (match_id,team,result,reported_by,created_at) VALUES (?, 'T2', ?, 'server', ?)", (mid, res_l, now))
    conn.commit()
    h.finalize_match(conn, mid)


def finalize_duo(conn, h, mid, a, b, result):
    pk = ":".join(sorted([a, b]))
    conn.execute("INSERT INTO matches (id,region,mode,pair_key,map,state,created_at,ended_at) VALUES (?, 'NA','duo',?,'Nuke','active',?,0)", (mid, pk, now))
    for sid in (a, b):
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES (?,?,?,?,0,0,1)",
            (mid, sid, pk, result),
        )
    conn.execute("INSERT INTO match_results (match_id,team,result,reported_by,created_at) VALUES (?,?,?,'server',?)", (mid, pk, result, now))
    conn.commit()
    h.finalize_match(conn, mid)


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    h = object.__new__(app.Handler)

    # ---------- 2. Solo ELO: flat +35 win / -35 loss, floor 100, draws 0 ----------
    W1, W2 = "76561198001000001", "76561198001000002"
    L1, L2 = "76561198001000003", "76561198001000004"
    LOW = "76561198001000005"
    for sid, name, elo in ((W1, "W1", 1000), (W2, "W2", 2500), (L1, "L1", 1000), (L2, "L2", 4500), (LOW, "Low", 120)):
        add_user(conn, sid, name, elo=elo, peak=elo)
    conn.commit()
    finalize_solo(conn, h, "solo-win", [W1, W2], [L1, L2])
    got = {r["steamid64"]: rowdict(r) for r in conn.execute("SELECT steamid64, elo, peak_elo FROM users")}
    print("solo win deltas:", {s: (got[s]["elo"], got[s]["peak_elo"]) for s in (W1, W2, L1, L2)})
    assert got[W1]["elo"] == 1035 and got[W2]["elo"] == 2535 and got[W2]["peak_elo"] == 2535
    assert got[L1]["elo"] == 965 and got[L2]["elo"] == 4465 and got[L2]["peak_elo"] == 4500
    mp = {r["steamid64"]: rowdict(r) for r in conn.execute("SELECT * FROM match_players WHERE match_id='solo-win'")}
    assert mp[W1]["elo_before"] == 1000 and mp[W1]["elo_after"] == 1035
    assert mp[L1]["elo_before"] == 1000 and mp[L1]["elo_after"] == 965
    # Loss at low ELO hits the 100 floor; never negative.
    finalize_solo(conn, h, "solo-low", [W1], [LOW])
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (LOW,)).fetchone()["elo"] == 100
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (W1,)).fetchone()["elo"] == 1070
    # Draw: 0 ELO movement for both sides, still recorded in history.
    before_draw = {r["steamid64"]: r["elo"] for r in conn.execute("SELECT steamid64, elo FROM users")}
    finalize_solo(conn, h, "solo-draw", [W1], [L1], res_w="D", res_l="D")
    after_draw = {r["steamid64"]: r["elo"] for r in conn.execute("SELECT steamid64, elo FROM users")}
    assert after_draw == before_draw
    hist = conn.execute("SELECT COUNT(*) FROM elo_history").fetchone()[0]
    assert hist == 8, hist  # 4 players (win) + 2 (low loss) + 2 (draw)
    print("solo flat +35/-35, floor 100, draw 0: ok")

    # ---------- 3. Duo-queued players: flat +20 win / -50 loss on the SAME player ELO ----------
    DA, DBB = "76561198001000011", "76561198001000012"
    for sid, name in ((DA, "DuoA"), (DBB, "DuoB")):
        add_user(conn, sid, name, elo=1000, peak=1000)
    conn.commit()
    finalize_duo(conn, h, "duo-w", DA, DBB, "W")
    pk = ":".join(sorted([DA, DBB]))
    for sid in (DA, DBB):
        row = conn.execute("SELECT elo, peak_elo FROM users WHERE steamid64=?", (sid,)).fetchone()
        assert row["elo"] == 1020 and row["peak_elo"] == 1020, (sid, dict(row))
    assert conn.execute("SELECT COUNT(*) FROM duo_pairs").fetchone()[0] == 0, "no separate duo-pair ELO ladder"
    finalize_duo(conn, h, "duo-l1", DA, DBB, "L")
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (DA,)).fetchone()["elo"] == 970
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (DBB,)).fetchone()["elo"] == 970
    finalize_duo(conn, h, "duo-l2", DA, DBB, "L")
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (DA,)).fetchone()["elo"] == 920
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (DBB,)).fetchone()["elo"] == 920
    # Duo floor: 120 - 50 = 70 -> 100 floor on the same player ELO.
    conn.execute("UPDATE users SET elo=120 WHERE steamid64 IN (?,?)", (DA, DBB))
    conn.commit()
    finalize_duo(conn, h, "duo-floor", DA, DBB, "L")
    for sid in (DA, DBB):
        row = conn.execute("SELECT elo, peak_elo FROM users WHERE steamid64=?", (sid,)).fetchone()
        assert row["elo"] == 100 and row["peak_elo"] == 1020, (sid, dict(row))
    duo_hist = conn.execute("SELECT COUNT(*) FROM elo_history WHERE mode='duo' AND pair_key=?", (pk,)).fetchone()[0]
    assert duo_hist == 8, duo_hist  # 4 matches, one history row per duo player, all on users.elo
    # Solo + duo both move the same users.elo: from the 100 floor a solo win (+35) makes 135.
    finalize_solo(conn, h, "duo-solo-mix", [DA], [DBB])
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (DA,)).fetchone()["elo"] == 135
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (DBB,)).fetchone()["elo"] == 100
    print("duo-queued +20/-50 on the same player ELO, no duo-pairs ladder, floor 100: ok")

    # ---------- 4. Streak computation (3+ consecutive wins/losses) ----------
    def add_finished_solo(conn, sid, results, start_ts, prefix):
        for i, res in enumerate(results):
            mid = f"{prefix}-{i}"
            ts = start_ts + i * 60
            conn.execute(
                "INSERT INTO matches (id,region,mode,map,state,created_at,ended_at) VALUES (?, 'NA','solo','Mirage','finished',?,?)",
                (mid, ts - 100, ts),
            )
            conn.execute(
                "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES (?,?,'T1',?,1000,1000,1)",
                (mid, sid, res),
            )

    STREAK_WIN = "76561198001000021"
    STREAK_LOSS = "76561198001000022"
    STREAK_TWO = "76561198001000023"
    STREAK_DRAW = "76561198001000024"
    STREAK_HIDDEN = "76561198001000025"
    STREAK_LONG = "76561198001000026"
    for sid, name, st in ((STREAK_WIN, "Three Wins", 1), (STREAK_LOSS, "Three Losses", 1), (STREAK_TWO, "Two Wins", 1),
                          (STREAK_DRAW, "Draw Break", 1), (STREAK_HIDDEN, "Private Stats", 0), (STREAK_LONG, "Long Run", 1)):
        add_user(conn, sid, name, show_stats=st)
    base = now - 50000
    # Oldest -> newest
    add_finished_solo(conn, STREAK_WIN, ["L", "W", "W", "W"], base, "sw")
    add_finished_solo(conn, STREAK_LOSS, ["W", "L", "L", "L"], base + 1000, "sl")
    add_finished_solo(conn, STREAK_TWO, ["W", "W"], base + 2000, "s2")
    add_finished_solo(conn, STREAK_DRAW, ["W", "W", "W", "D"], base + 3000, "sd")
    add_finished_solo(conn, STREAK_HIDDEN, ["W", "W", "W", "W"], base + 4000, "sh")
    add_finished_solo(conn, STREAK_LONG, ["W", "W", "W", "W", "W", "L", "W", "W", "W", "W"], base + 5000, "sx")
    conn.commit()

    def stats_of(sid):
        return app.player_stats(conn, sid)

    s = stats_of(STREAK_WIN)
    assert s["streak"] == 3 and s["streakDelta"] == 105, (s["streak"], s["streakDelta"])
    s = stats_of(STREAK_LOSS)
    assert s["streak"] == -3 and s["streakDelta"] == -105, (s["streak"], s["streakDelta"])
    s = stats_of(STREAK_TWO)
    assert s["streak"] == 2 and s["streakDelta"] == 70
    s = stats_of(STREAK_DRAW)
    assert s["streak"] == 0 and s["streakDelta"] == 0, "a draw must end the streak"
    s = stats_of(STREAK_HIDDEN)
    assert s["streak"] == 4 and s["streakDelta"] == 140
    s = stats_of(STREAK_LONG)
    assert s["streak"] == 4 and s["streakDelta"] == 140, (s["streak"], s["streakDelta"])

    # Profile payload carries streak info for the header chip even when stats are private.
    for sid, want_streak, want_delta in ((STREAK_WIN, 3, 105), (STREAK_LOSS, -3, -105), (STREAK_TWO, 2, 70),
                                         (STREAK_DRAW, 0, 0), (STREAK_HIDDEN, 4, 140), (STREAK_LONG, 4, 140)):
        up = app.user_public(conn, sid)
        assert up["streak"] == want_streak and up["streakDelta"] == want_delta, (sid, up["streak"], up["streakDelta"])
    assert app.user_public(conn, STREAK_HIDDEN)["show_stats"] == 0
    # Mixed queue streak: two solo wins (+35 each) then a duo-queued win (+20) = 3W, +90.
    STREAK_MIX = "76561198001000029"
    add_user(conn, STREAK_MIX, "Mixed Streak")
    for mid, mmode, pkx, qm, res, ts in (
        ("sm-1", "solo", "", "solo", "W", base + 7000),
        ("sm-2", "solo", "", "solo", "W", base + 7060),
        ("sm-3", "duo", "x:y", "duo", "W", base + 7120),
    ):
        conn.execute(
            "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at,ended_at) VALUES (?, 'NA',?,?,'Mirage','finished',?,?)",
            (mid, mmode, pkx, ts - 50, ts),
        )
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed,queue_mode,pair_key) VALUES (?,?,'T1',?,1000,1000,1,?,?)",
            (mid, STREAK_MIX, res, qm, pkx),
        )
    conn.commit()
    mix = app.player_stats(conn, STREAK_MIX)
    assert mix["matches"] == 3 and mix["wins"] == 3 and mix["duoMatches"] == 1 and mix["soloMatches"] == 2, mix
    assert mix["duoPct"] == 33.3 and mix["streak"] == 3 and mix["streakDelta"] == 90, (mix["duoPct"], mix["streak"], mix["streakDelta"])
    mix_pub = app.user_public(conn, STREAK_MIX)
    assert mix_pub["streak"] == 3 and mix_pub["streakDelta"] == 90
    # Current tier is exposed with every profile/agent payload.
    up8000 = add_user(conn, "76561198001000027", "Top Tier", elo=8000, peak=8000)
    conn.commit()
    top_public = app.user_public(conn, up8000)
    assert top_public["rank"] == "Level 8" and top_public["rankTier"] == 8 and top_public["rankColor"] == tiers[7][2]
    mid_public = app.user_public(conn, STREAK_WIN)
    assert mid_public["rank"] == "Level 1" and mid_public["rankTier"] == 1 and mid_public["rankColor"] == "#4898e6"
    print("profile streak (3+ wins/losses, ELO total, draws break, private stats): ok")

    # ---------- 5. Unified duo-queued streak deltas (+20/-50) + most-played partner records ----------
    DS = [f"765611980010001{i:02d}" for i in range(1, 5)]
    for i, sid in enumerate(DS):
        add_user(conn, sid, f"DuoStreak{i}", elo=1000)
    conn.commit()
    dsa, dsb = DS[0], DS[1]
    pk2 = ":".join(sorted([dsa, dsb]))

    def add_finished_duo(conn, a, b, results, start_ts, prefix):
        pk = ":".join(sorted([a, b]))
        for i, res in enumerate(results):
            mid = f"{prefix}-{i}"
            ts = start_ts + i * 60
            conn.execute(
                "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at,ended_at) VALUES (?, 'NA','duo',?,'Nuke','finished',?,?)",
                (mid, pk, ts - 100, ts),
            )
            for sid in (a, b):
                conn.execute(
                    "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES (?,?,?,?,1000,1000,1)",
                    (mid, sid, pk, res),
                )

    add_finished_duo(conn, dsa, dsb, ["W", "W", "W", "L", "L", "L"], now - 20000, "dsl")
    conn.commit()
    partners = app.duo_partnerships(conn, dsa)
    partner_b = [p for p in partners if p["partner"]["steamid64"] == dsb][0]
    assert partner_b["matches"] == 6 and partner_b["wins"] == 3 and partner_b["losses"] == 3 and partner_b["winrate"] == 50.0
    assert "elo" not in partner_b and "streak" not in partner_b, "no separate duo ELO on partner records"
    # Last 3 are duo losses: streak -3, ELO delta -150 (3 × -50) on the unified ladder stats.
    ds = app.player_stats(conn, dsa)
    assert ds["matches"] == 6 and ds["duoMatches"] == 6 and ds["duoPct"] == 100.0
    assert ds["streak"] == -3 and ds["streakDelta"] == -150, (ds["streak"], ds["streakDelta"])
    dsc, dsd = DS[2], DS[3]
    add_finished_duo(conn, dsc, dsd, ["W", "W", "W"], now - 10000, "dsw")
    conn.commit()
    partner_d = [p for p in app.duo_partnerships(conn, dsc) if p["partner"]["steamid64"] == dsd][0]
    assert partner_d["matches"] == 3 and partner_d["wins"] == 3
    dd = app.player_stats(conn, dsc)
    assert dd["streak"] == 3 and dd["streakDelta"] == 60 and dd["duoPct"] == 100.0, (dd["streak"], dd["streakDelta"], dd["duoPct"])
    print("unified duo-queued streak deltas (+20/-50) + most-played partner records: ok")

    # ---------- 6. Badges follow the 4K/6K/8K milestones above the 3,500 start ----------
    badge_ids = [b["id"] for b in badges.BADGES]
    for old in ("elo-1150", "elo-1300", "elo-1500", "elo-1750", "elo-2000", "elo-12000", "elo-15000"):
        assert old not in badge_ids, old
    for want in ("elo-4000", "elo-6000", "elo-8000"):
        assert want in badge_ids, want
    assert len(badge_ids) == 18, len(badge_ids)
    top_badges = {b["id"]: b["earned"] for b in badges.compute_badges(conn, up8000)}
    for want in ("elo-4000", "elo-6000", "elo-8000"):
        assert top_badges[want] is True, want
    low_badges = {b["id"]: b["earned"] for b in badges.compute_badges(conn, W1)}
    assert low_badges["elo-4000"] is False and "elo-2000" not in low_badges and "elo-15000" not in low_badges
    print("ELO milestone badges aligned to 4K/6K/8K: ok")

    # ---------- 7. Public config exposes rank ladder + ELO rules ----------
    cfg = app.public_config(conn, False)
    assert len(cfg["ranks"]) == 9 and cfg["ranks"][8]["name"] == "Level 8"
    assert cfg["eloRules"] == {"start": 3500, "floor": 100, "range": 1000, "soloWin": 35, "soloLoss": -35,
                               "duoWin": 20, "duoLoss": -50, "streakMin": 3}
    print("public config rank ladder + eloRules: ok")

    # ---------- 8. Matchmaker: only players within 1,000 ELO of each other ----------
    conn.execute("DELETE FROM match_results")
    conn.execute("DELETE FROM match_players")
    conn.execute("DELETE FROM matches")
    conn.execute("DELETE FROM lobbies")
    conn.execute("DELETE FROM elo_history")
    conn.execute("DELETE FROM duo_pairs")
    conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('matchmaking_open','1')")
    conn.execute(
        "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
        "VALUES ('srv-elo','ELO NA','NA','manual','','203.0.113.50:27015','127.0.0.1:27015','steam://connect/203.0.113.50:27015','online',100,?,?)",
        (now, now),
    )
    conn.commit()
    SC = [0]

    def queue_players(conn, elos, region="NA"):
        SC[0] += 1
        tag = f"q{SC[0]:02d}"
        sids = []
        for i, elo in enumerate(elos):
            sid = f"765611980020{SC[0]:02d}{i:03d}"
            add_user(conn, sid, f"{tag}-{i}", elo=elo, region=region, invited_by="creator")
            conn.execute(
                "INSERT INTO lobbies (id,code,region,mode,host,state,map_prefs,host_ready,guest_ready,search_started_at,created_at,updated_at) "
                "VALUES (?,?,?,'solo',?,'finding','[]',1,0,?,?,?)",
                (f"L{tag}{i}", f"C{tag}{i}", region, sid, now + i + SC[0] * 1000, now + i + SC[0] * 1000, now + i + SC[0] * 1000),
            )
            sids.append(sid)
        conn.commit()
        return sids

    def reset_play(conn):
        conn.execute("DELETE FROM match_results")
        conn.execute("DELETE FROM match_players")
        conn.execute("DELETE FROM matches")
        conn.execute("DELETE FROM lobbies")
        conn.commit()

    def match_elos(conn, mid):
        return [r["elo"] for r in conn.execute(
            "SELECT u.elo FROM match_players mp JOIN users u ON u.steamid64=mp.steamid64 WHERE mp.match_id=?", (mid,)
        )]

    # 8a. In range (500 apart) -> match.
    sids = queue_players(conn, [1000] * 5 + [1500] * 5)
    made = matchmaker.form_matches(conn)
    assert len(made) == 1, made
    m1_players = {r[0] for r in conn.execute("SELECT steamid64 FROM match_players WHERE match_id=?", (made[0],))}
    assert m1_players == set(sids)
    assert max(match_elos(conn, made[0])) - min(match_elos(conn, made[0])) <= 1000
    print("queue in-range group forms:", len(made))

    # 8b. Exactly 1,000 apart -> allowed.
    reset_play(conn)
    sids = queue_players(conn, [1000] * 5 + [2000] * 5)
    made = matchmaker.form_matches(conn)
    assert len(made) == 1, made
    elos = match_elos(conn, made[0])
    assert max(elos) - min(elos) == 1000
    print("queue boundary exactly 1,000 apart: allowed")

    # 8c. 1,001 apart -> no match; lobbies keep searching.
    reset_play(conn)
    sids = queue_players(conn, [1000] * 5 + [2001] * 5)
    made = matchmaker.form_matches(conn)
    assert made == [], made
    finding = conn.execute("SELECT COUNT(*) FROM lobbies WHERE state='finding'").fetchone()[0]
    assert finding == 10, finding
    # Adding 5 more low players lets the 10 low players match while the 5 highs keep waiting.
    extra = queue_players(conn, [1000] * 5)
    made = matchmaker.form_matches(conn)
    print("1,001 apart rejected; compatible subset forms after extra lows join:", len(made))
    assert len(made) == 1, made
    low_elos = match_elos(conn, made[0])
    assert max(low_elos) == 1000 and min(low_elos) == 1000, low_elos
    low_ids = set(sids[:5] + extra)
    matched_ids = {r[0] for r in conn.execute("SELECT steamid64 FROM match_players WHERE match_id=?", (made[0],))}
    assert matched_ids == low_ids, (len(matched_ids), len(low_ids))
    still = conn.execute("SELECT COUNT(*) FROM lobbies WHERE host IN ({}) AND state='finding'".format(",".join("?" for _ in sids[5:])), sids[5:]).fetchone()[0]
    assert still == 5, still
    # Earliest lone high cannot pull in lows; the low group still forms.
    reset_play(conn)
    high_first = queue_players(conn, [7000] + [1000] * 10)
    made = matchmaker.form_matches(conn)
    assert len(made) == 1, made
    matched_ids = {r[0] for r in conn.execute("SELECT steamid64 FROM match_players WHERE match_id=?", (made[0],))}
    assert high_first[0] not in matched_ids and len(matched_ids) == 10
    assert conn.execute("SELECT state FROM lobbies WHERE host=?", (high_first[0],)).fetchone()["state"] == "finding"
    print("earliest out-of-range lobby stays waiting, compatible 10 form: ok")

    # 8d. make_match defense in depth: direct call with spread > 1000 returns "".
    reset_play(conn)
    direct = []
    for i in range(10):
        sid = f"765611980030000{i:02d}"
        add_user(conn, sid, f"direct{i}", elo=1000 + i * 400)
        direct.append({"id": f"Ldirect{i}", "host": sid})
    conn.commit()
    assert matchmaker.make_match(conn, "NA", direct, "srv-elo") == ""
    # Direct spread of 1,001 also rejects (9 at 1000, 1 at 2001).
    direct2 = []
    for i in range(10):
        sid = f"765611980030001{i:02d}"
        add_user(conn, sid, f"directb{i}", elo=1000 if i < 9 else 2001)
        direct2.append({"id": f"Ldirectb{i}", "host": sid})
    conn.commit()
    assert matchmaker.make_match(conn, "NA", direct2, "srv-elo") == ""
    # Direct spread of exactly 1,000 builds a match.
    direct3 = []
    for i in range(10):
        sid = f"765611980030002{i:02d}"
        add_user(conn, sid, f"directc{i}", elo=1000 if i < 9 else 2000)
        direct3.append({"id": f"Ldirectc{i}", "host": sid})
    conn.commit()
    assert matchmaker.make_match(conn, "NA", direct3, "srv-elo") != ""
    print("make_match enforces the 1,000 ELO window directly: ok")
    conn.commit()

# ---------- 9. Static wiring (server + UI) ----------
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


app_py = text("app.py")
for needle in ('match_player_deltas(r, qm)', "def match_player_elo_mode", "def match_player_deltas",
               "def current_streak_rows", "def elo_streak", "def top_elo_holders", "def ladder_place_for",
               "elo_streak(conn, steamid64)", 'def player_stats(conn, steamid64: str, mode: str = "all")',
               '"mode": "all"', '"duoPct": round(duo_matches / n * 100, 1)',
               '"duoMatches": duo_matches', '"soloMatches": n - duo_matches', "ELO_FLOOR", "rank_index(",
               '"ranks": rank_ladder()', '"streakDelta": streak_delta'):
    assert needle in app_py, "app.py missing ELO wiring " + needle
assert "18 if result" not in app_py and "-16 if" not in app_py, "old variable ELO deltas still in app.py"
assert "duo_pairs" not in app_py, "app.py must not use the old separate duo-pair ELO ladder"
for needle in ("AND m.mode IN ('solo','duo')", "ONE unified leaderboard", "same ELO"):
    assert needle in app_py, "app.py missing unified ladder wiring " + needle
mm_py = text("matchmaker.py")
for needle in ("from config import ELO_RANGE, ELO_START", "host_elo", "guest_elo", "nhi - nlo <= elo_range", "max(elos) - min(elos) > ELO_RANGE",
               "pick_compatible(candidates, blocked_pairs(conn), 10, ELO_RANGE)", "team_split(units)"):
    assert needle in mm_py, "matchmaker.py missing ELO window wiring " + needle
cfg_py = text("config.py")
for needle in ("SOLO_WIN = 35", "SOLO_LOSS = -35", "DUO_WIN = 20", "DUO_LOSS = -50", "ELO_RANGE = 1000",
               "ELO_START = 3500", "RANK_TIERS = 8", '"Level 8"', "def rank_index", "def rank_ladder", "def elo_delta"):
    assert needle in cfg_py, "config.py missing " + needle
app_js = text("static/js/app.js")
for needle in ("Q.rankBadge = function", "Q.rankLevel = function", "Q.eloStreak = function", "rank-badge rank-t", "streak-chip",
               "eloRules", "streakMin", "W' : 'L') + ' streak'"):
    assert needle in app_js, "app.js missing rank/streak helper " + needle
profile_js = text("static/js/profile.js")
for needle in ("Q.rankBadge(p)", "Q.eloStreak(p.streak, p.streakDelta)", "Duo queue games", "duo-share", "st.duoPct",
               "Most played duo partners", "Overall stats", "duo games together"):
    assert needle in profile_js, "profile.js missing " + needle
for gone in ("Overall record", "Rank #", "Solo + duo-queued", "Ranked matches"):
    assert gone not in profile_js, "profile.js still has removed profile copy: " + gone
assert ".duo-share {" in text("static/css/app.css") and ".duo-share-head strong {" in text("static/css/app.css"), "app.css missing duo queue share styles"
assert "Q.eloStreak(d.streak, d.streakDelta)" not in profile_js and "duo ELO" not in profile_js
lb_js = text("static/js/leaderboard.js")
for needle in ("Q.rankBadge(p)", "renderRankLadder", "ELO Ranks", "Q.rankLevel({ rank: r.name", "rank-ladder-name", "Below 1,000 ELO",
               "/api/leaderboard?region=", "ELO starts at ", "; if duo queued you receive +",
               " for a loss' +", ". Queued matches players within ", " ELO.</p>' +",
               ">1,000 → 8,000</span>", "Number(rules.range) : 1000", "Number(rules.start) : 3500"):
    assert needle in lb_js, "leaderboard.js missing " + needle
for gone_copy in ("Players start at ", "players who queue with a duo receive +", "ELO of each other.</p>", "1,000 → 8,000 · every 1,000 ELO"):
    assert gone_copy not in lb_js, "leaderboard.js still has old ELO panel copy: " + gone_copy
assert "15,000" not in lb_js and "Number(rules.range) : 3000" not in lb_js, "leaderboard.js still has old 15-tier / 3,000 range values"
# ELO Ranks player-count pills between rank name and ELO number, fed by /api/leaderboard rankCounts.
for needle in ("rankCounts", "rank-count", "rank-range", "' ' + (n === 1 ? 'player' : 'players')", "renderRankLadder();"):
    assert needle in lb_js, "leaderboard.js missing rank-count wiring " + needle
assert "rankCounts" in app_py, "app.py /api/leaderboard should return rankCounts"
assert ".rank-count {" in text("static/css/app.css") and ".rank-ladder-item .rank-range { margin-left: auto; }" in text("static/css/app.css"), "app.css missing rank-count pill styles"
app_js_elo = text("static/js/app.js")
assert "Math.min(8, Math.floor(elo / 1000))" in app_js_elo and "Math.min(8, Math.round(tier))" in app_js_elo
assert "Level ' + tier" in app_js_elo and "Tier ' + tier" not in app_js_elo and "Math.min(15" not in app_js_elo and "/15" not in app_js_elo
assert "ELO rank designs" not in lb_js, "old 'ELO rank designs' heading still present"
assert "mode-seg" not in lb_js and "d.pairs" not in lb_js and "Duo ELO" not in lb_js and "No duo pairs" not in lb_js, "duo leaderboard remnants in leaderboard.js"
assert "Top 10 overall on the unified ladder hold these rewards" not in lb_js, "removed rewards footnote still present"
assert "Rank badges glow from Tier 8" not in lb_js, "removed ELO rules copy still present"
lb_html = text("static/leaderboard.html")
assert 'id="rank-ladder"' in lb_html
assert "mode-seg" not in lb_html and "data-m=" not in lb_html, "mode toggle still on leaderboard page"
assert "CS2 rankings use confirmed Queued matches only" not in lb_html, "removed leaderboard footer paragraph still present"
assert "kept separate" not in text("static/how-it-works.html"), "how-it-works still says solo/duo kept separate"
assert "Q.rankBadge(p)" in text("static/js/compare.js"), "compare.js should use Q.rankBadge"
# Home's Top players table was removed (rewards holders list only); no rank badges needed there anymore.
assert "Q.rankBadge" not in text("static/js/home.js") and "home-ladder" not in text("static/js/home.js")
css = text("static/css/app.css")
for needle in (".rank-badge.rank-t1", ".rank-badge.rank-t4", ".rank-badge.rank-t8", ".streak-chip.win", ".streak-chip.loss",
               ".rank-ladder-item", "color-mix(in srgb", "grid-template-columns: repeat(8, minmax(0, 1fr))"):
    assert needle in css, "app.css missing " + needle
# 8 tier badges: the former Tier 8-15 glow levels now apply to Tier 1-8 in order; no rank-t9..t15 classes remain.
assert ".rank-badge.rank-t1 {" in css and ".rank-badge.rank-t8 {" in css
for gone_tier in ("t9", "t10", "t11", "t12", "t13", "t14", "t15"):
    assert ".rank-badge.rank-" + gone_tier + " {" not in css, "stale rank badge class rank-" + gone_tier
for needle in ("+35", "−35", "+20", "−50", "1,000 ELO", "8,000"):
    assert needle in text("static/how-it-works.html"), "how-it-works missing ELO rule copy " + needle
    assert needle in text("static/index.html"), "index missing ELO rule copy " + needle
# Play's Queue up header uses the short subtext (region picker + server status stay on the same row);
# the 1,000 ELO queue window is documented in the home FAQ chart and How it works.
assert "within 1,000 ELO" in text("static/index.html") and "within 1,000 ELO" in text("static/how-it-works.html")
for gone_txt in ("within 3,000 ELO", "15,000", "15 tiers", "Supreme", "Sovereign", "Paragon", "Immortal", "Ascendant", "Mythic"):
    assert gone_txt not in text("static/index.html"), "index still has old 15-tier/3,000 copy: " + gone_txt
    assert gone_txt not in text("static/how-it-works.html"), "how-it-works still has old 15-tier/3,000 copy: " + gone_txt
lobby_html_elo = text("static/lobby.html")
assert "Grind Matchmaking to climb the ELO ladder across NA, EU and Asia." in lobby_html_elo
assert "Top 10 players at the end of each season receive free skin rewards!" in lobby_html_elo
assert "Ranked solo 5v5 matchmaking. Queue up, play on real servers, and climb the leaderboard." not in lobby_html_elo
assert "Queue up while servers are open" not in lobby_html_elo and "Players are matched only with others within 3,000 ELO" not in lobby_html_elo
# Home FAQ chart: 8 tiers, former Tier 8-15 colors in order, all glowing.
idx = text("static/index.html")
for needle in ("elo-ladder-levels", "rank-level rank-t1 rank-level-sm",
               'style="--rank-color:#4898e6"', "Level 1 · 1,000 ELO", "Level 8 · 8,000 ELO",
               "8 levels · every 1,000 ELO", "Matched within 1,000 ELO", "#4898e6", "#efd48a"):
    assert needle in idx, "home ELO chart missing " + needle
assert "elo-lvl-name" not in idx, "home FAQ icons should not have Level text underneath"
for gone in ("elo-ladder-bar", "elo-ladder-nums"):
    assert gone not in idx, "home ELO chart should use level cubes, not old bar/nums: " + gone
OLD_LEVEL_NAMES = ("Recruit", "Contender", "Challenger", "Elite", "Master", "Apex", "Veteran", "Vanguard")
for gone in OLD_LEVEL_NAMES:
    assert gone not in idx, "home ELO chart still uses old level name: " + gone
    assert gone not in text("static/how-it-works.html"), "how-it-works still uses old level name: " + gone
assert "Tier 9 ·" not in idx and "15,000" not in idx and "15 tiers" not in idx, "home chart still has tiers above 8"
for gone in ("#e0559b", "#6ee7a0", "#f25f6b", "#a3e66b", "#f3e8c8", "#9aa9bd"):
    assert gone not in idx, "old/rainbow rank color still in home chart: " + gone
# Leaderboard + site rank tints use the former Tier 8-15 palette in order 1-8.
BLUE_GOLD = ["#4898e6", "#3989d8", "#2f78c8", "#2567b0", "#1e5896", "#a07d38", "#c8a55e", "#efd48a"]
assert [t[2] for t in config.RANKS] == ["#7f95b3"] + BLUE_GOLD, [t[2] for t in config.RANKS]
assert len(set(BLUE_GOLD)) == 8
for old_tint in ("#8ea9c9", "#4da3ff", "#38d0ff", "#3fe0c5", "#6ee7a0", "#a3e66b", "#e8d76a", "#f5c451",
                 "#f59e4a", "#f07b4f", "#f25f6b", "#e0559b", "#b47cf5", "#f3e8c8"):
    assert old_tint not in cfg_py, "rainbow rank tint still in config.RANKS: " + old_tint
import re as _re
assert _re.findall(r'class="rank-level rank-t[1-8] rank-level-sm" style="--rank-color:(#[0-9a-f]{6})"', idx) == BLUE_GOLD, "home chart palette out of sync with config.RANKS"
for needle in (".elo-ladder-levels {", ".elo-lvl .rank-level {", ".rank-level.rank-t1 {",
               ".faq-no, .faq-yes, .faq-region-hi {", ".faq-client-action {"):
    assert needle in css, "app.css missing chart/FAQ style " + needle
badges_py = text("badges.py")
for needle in ('"elo-4000"', '"elo-6000"', '"elo-8000"', "4,000 peak ELO", "6,000 peak ELO", "8,000 peak ELO",
               "AND m.mode IN ('solo','duo')"):
    assert needle in badges_py, "badges.py missing " + needle
for gone_badge in ('"elo-12000"', '"elo-15000"', "12,000 peak ELO", "15,000 peak ELO", "Immortal", "Supreme"):
    assert gone_badge not in badges_py, "badges.py still has unreachable badge " + gone_badge
print("ELO static wiring (ui, copy, matchmaker, badges): ok")
print("ELO RULES TEST: ALL PASS")
