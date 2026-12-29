"""Pre-match ELO registration: queue type (solo/duo) + locked +/- deltas are recorded
at match creation and verified before finalization. Duo pairs only move their own
duo_pairs ladder (+20/-50); solos in the same lobby move only their own users.elo
(+35/-35). Invalid/tampered registration cannot spill ELO onto other players."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import match_admin  # noqa: E402
import match_elo  # noqa: E402
import matchmaker  # noqa: E402
from db import rowdict  # noqa: E402

# ---------- 1. Registration plan validation (pre-match) ----------
A, B, C, D = "76561198100000001", "76561198100000002", "76561198100000003", "76561198100000004"
plan = match_elo.plan_registration("solo", "", [A, B, C, D])
assert all(p["queue_mode"] == "solo" and p["pair_key"] == "" and p["elo_win"] == 35 and p["elo_loss"] == -35 for p in plan.values())
pair_plan = match_elo.plan_registration("duo", B + ":" + A, [A, B, C, D])  # unsorted input normalizes
assert pair_plan[A]["queue_mode"] == "duo" and pair_plan[A]["pair_key"] == ":".join(sorted([A, B]))
assert pair_plan[B] == pair_plan[A] and pair_plan[A]["elo_win"] == 20 and pair_plan[A]["elo_loss"] == -50
assert pair_plan[C]["queue_mode"] == "solo" and pair_plan[C]["elo_win"] == 35 and pair_plan[C]["elo_loss"] == -35
two_plan = match_elo.plan_registration("duo", A + ":" + B + "," + C + ":" + D, [A, B, C, D])
assert two_plan[A]["pair_key"] == two_plan[B]["pair_key"] == ":".join(sorted([A, B]))
assert two_plan[C]["pair_key"] == two_plan[D]["pair_key"] == ":".join(sorted([C, D]))
assert two_plan[A]["pair_key"] != two_plan[C]["pair_key"]
for mode, pk, ids, why in (
    ("duo", "", [A, B], "duo match needs a pair"),
    ("duo", A + ":" + A, [A, B], "same player pair"),
    ("duo", A + ":76561198100009999", [A, B], "pair member not in match"),
    ("duo", A + ":" + B + "," + A + ":" + C, [A, B, C], "player in two pairs"),
    ("duo", A + ":B", [A, B], "malformed pair"),
    ("duo", A + ":" + B + "," + B + ":" + A, [A, B], "duplicate reversed pair"),
    ("solo", "", [A, A], "duplicate player"),
):
    try:
        match_elo.plan_registration(mode, pk, ids)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid registration accepted: " + why)
print("pre-match registration plan validation: ok")

TMP = Path("/tmp/qeloregtest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()
QID = [5000]
NEXT = [100000001]


def add_user(conn, name, elo=1000, peak=None, region="NA"):
    sid = "76561198" + f"{NEXT[0]:09d}"
    NEXT[0] += 1
    QID[0] += 1
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,invited_by,display_name,created_at,last_seen_at,region,elo,peak_elo) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (sid, QID[0], f"REG{QID[0]:05d}", "creator", name, now, now, region, elo, elo if peak is None else peak),
    )
    return sid


def add_group(conn, n, tag):
    return [add_user(conn, f"{tag}{i}") for i in range(1, n + 1)]


def server_result(conn, h, mid, scores, team_of, players=None):
    """Push a server result (teams scoreline) through apply_server_result."""
    payload = []
    for sid in (players or list(team_of)):
        payload.append({"steamid64": sid, "team": team_of[sid], "kills": 15, "deaths": 10, "assists": 3,
                        "adr": 80.0, "hs_pct": 50.0, "kast": 72.0, "rating": 1.1})
    msg, status = h.apply_server_result(conn, mid, {"teams": scores, "players": payload})
    assert status == 200, (msg, status)
    return msg


def reg_rows(conn, mid):
    return {r["steamid64"]: rowdict(r) for r in conn.execute("SELECT * FROM match_players WHERE match_id=?", (mid,))}


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(match_players)")}
    assert {"queue_mode", "pair_key", "elo_win", "elo_loss"}.issubset(cols), cols
    h = object.__new__(app.Handler)

    # ---------- 2. Matchmaker registration: every matchmade player is locked solo ----------
    mm_users = add_group(conn, 10, "MM")
    conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('matchmaking_open','1')")
    conn.execute(
        "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
        "VALUES ('srv-reg','REG NA','NA','manual','','203.0.113.60:27015','127.0.0.1:27015','steam://connect/203.0.113.60:27015','online',20,?,?)",
        (now, now),
    )
    for i, sid in enumerate(mm_users):
        conn.execute(
            "INSERT INTO lobbies (id,code,region,mode,host,state,map_prefs,host_ready,guest_ready,search_started_at,created_at,updated_at) "
            "VALUES (?,?, 'NA','solo',?,'finding','[]',1,0,?,?,?)",
            (f"Lreg{i}", f"CREG{i}", sid, now + i, now + i, now + i),
        )
    conn.commit()
    made = matchmaker.form_matches(conn)
    assert len(made) == 1, made
    mm_mid = made[0]
    rows = reg_rows(conn, mm_mid)
    assert len(rows) == 10
    for sid, r in rows.items():
        assert r["queue_mode"] == "solo" and r["pair_key"] == "" and r["elo_win"] == 35 and r["elo_loss"] == -35, (sid, r)
    assert match_elo.verify_registration(conn, mm_mid) == []
    conn.execute("UPDATE matches SET state='active' WHERE id=?", (mm_mid,))
    conn.commit()
    team_of = {sid: ("T1" if r["team"] == "T1" else "T2") for sid, r in rows.items()}
    server_result(conn, h, mm_mid, {"T1": 16, "T2": 9}, team_of)
    for sid, r in rows.items():
        cur = conn.execute("SELECT elo, peak_elo FROM users WHERE steamid64=?", (sid,)).fetchone()
        want = 1035 if r["team"] == "T1" else 965
        assert cur["elo"] == want and cur["peak_elo"] == (1035 if r["team"] == "T1" else 1000), (sid, dict(cur), want)
        mpr = conn.execute("SELECT elo_before, elo_after FROM match_players WHERE match_id=? AND steamid64=?", (mm_mid, sid)).fetchone()
        assert mpr["elo_before"] == 1000 and mpr["elo_after"] == want
    assert conn.execute("SELECT COUNT(*) FROM elo_history WHERE match_id=? AND mode='solo'", (mm_mid,)).fetchone()[0] == 10
    print("matchmaker locks all 10 players as solo (+35/-35) and verifies: ok")

    # ---------- 3. Manual match registration validation + duo/solo split ----------
    before_matches = conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    g = add_group(conn, 10, "MIX")
    t1, t2 = g[:5], g[5:]
    for bad_kwargs in (
        dict(team1=t1, team2=t2, mode="duo", pair_key=""),
        dict(team1=t1, team2=t2, mode="duo", pair_key=g[0] + ":76561198100009999"),
        dict(team1=t1, team2=t2, mode="duo", pair_key=g[0] + ":" + g[1] + "," + g[0] + ":" + g[2]),
    ):
        try:
            match_admin.create_manual_match(conn, **bad_kwargs)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid manual registration accepted: " + str(bad_kwargs))
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == before_matches
    # Invalid duo registration must not leave half-created rows.
    assert conn.execute("SELECT COUNT(*) FROM match_players WHERE match_id NOT IN (SELECT id FROM matches)").fetchone()[0] == 0

    # Mixed lobby: A/B duo (input reversed), other 8 solo.
    da, dbb = g[0], g[1]
    mid = match_admin.create_manual_match(conn, t1, t2, mode="duo", pair_key=dbb + ":" + da, state="active")
    mrow = conn.execute("SELECT mode, pair_key FROM matches WHERE id=?", (mid,)).fetchone()
    assert mrow["mode"] == "duo" and mrow["pair_key"] == ":".join(sorted([da, dbb]))
    rows = reg_rows(conn, mid)
    for sid, r in rows.items():
        if sid in (da, dbb):
            assert r["queue_mode"] == "duo" and r["pair_key"] == mrow["pair_key"], r
            assert r["elo_win"] == 20 and r["elo_loss"] == -50, r
        else:
            assert r["queue_mode"] == "solo" and r["pair_key"] == "", r
            assert r["elo_win"] == 35 and r["elo_loss"] == -35, r
    assert match_elo.verify_registration(conn, mid) == []
    print("manual mixed lobby: duo pair locked +20/-50, other 8 locked solo +35/-35: ok")

    # ---------- 4. Finalizing the mixed lobby: duo pair moves ONLY its duo ladder ----------
    team_of = {sid: ("T1" if sid in t1 else "T2") for sid in g}
    server_result(conn, h, mid, {"T1": 16, "T2": 11}, team_of)
    assert conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()["state"] == "finished"
    a_s, b_s = sorted([da, dbb])
    pair = conn.execute("SELECT elo, peak_elo FROM duo_pairs WHERE a=? AND b=?", (a_s, b_s)).fetchone()
    assert pair["elo"] == 1020 and pair["peak_elo"] == 1020, dict(pair)
    assert conn.execute("SELECT COUNT(*) FROM duo_pairs").fetchone()[0] == 1
    rows = reg_rows(conn, mid)
    for sid in g:
        u = conn.execute("SELECT elo, peak_elo FROM users WHERE steamid64=?", (sid,)).fetchone()
        hist = conn.execute("SELECT mode, pair_key, elo FROM elo_history WHERE match_id=? AND steamid64=?", (mid, sid)).fetchall()
        if sid in (da, dbb):
            # Duo players: pair ladder +20; their solo ELO and peak are untouched.
            assert u["elo"] == 1000 and u["peak_elo"] == 1000, (sid, dict(u))
            assert len(hist) == 1 and hist[0]["mode"] == "duo" and hist[0]["pair_key"] == mrow["pair_key"] and hist[0]["elo"] == 1020
            assert rows[sid]["elo_before"] == 1000 and rows[sid]["elo_after"] == 1020
        else:
            # Solo players: only their own solo ELO moves +35 / -35; no duo history.
            want = 1035 if sid in t1 else 965
            assert u["elo"] == want and u["peak_elo"] == (want if sid in t1 else 1000), (sid, dict(u), want)
            assert len(hist) == 1 and hist[0]["mode"] == "solo" and hist[0]["pair_key"] == "" and hist[0]["elo"] == want
            assert rows[sid]["elo_before"] == 1000 and rows[sid]["elo_after"] == want
            assert not conn.execute("SELECT 1 FROM duo_pairs WHERE a=? OR b=?", (sid, sid)).fetchone()
    print("mixed lobby finalized: duo A:B = 1020 only; solos ±35; no spill onto lobby or solo ELO: ok")

    # ---------- 5. Losing duo pair: -50 on the pair only, solo ELO untouched ----------
    # Second lobby: pair g[2]:g[3] on the losing T2 side; solos win/lose normally.
    t1b, t2b = [g[0], g[1], g[4], g[5], g[6]], [g[2], g[3], g[7], g[8], g[9]]
    before_solo = {sid: rowdict(conn.execute("SELECT elo, peak_elo FROM users WHERE steamid64=?", (sid,)).fetchone()) for sid in g}
    mid2 = match_admin.create_manual_match(conn, t1b, t2b, mode="duo", pair_key=g[3] + ":" + g[2], state="active")
    assert match_elo.verify_registration(conn, mid2) == []
    team_of2 = {sid: ("T1" if sid in t1b else "T2") for sid in g}
    server_result(conn, h, mid2, {"T1": 16, "T2": 13}, team_of2)
    c_s, d_s = sorted([g[2], g[3]])
    pair2 = conn.execute("SELECT elo, peak_elo FROM duo_pairs WHERE a=? AND b=?", (c_s, d_s)).fetchone()
    assert pair2["elo"] == 950 and pair2["peak_elo"] == 1000, dict(pair2)
    assert conn.execute("SELECT elo FROM duo_pairs WHERE a=? AND b=?", (a_s, b_s)).fetchone()["elo"] == 1020
    for sid in g:
        u = conn.execute("SELECT elo, peak_elo FROM users WHERE steamid64=?", (sid,)).fetchone()
        if sid in (g[2], g[3]):
            assert u["elo"] == before_solo[sid]["elo"] and u["peak_elo"] == before_solo[sid]["peak_elo"], (sid, dict(u), before_solo[sid])
        elif sid in t1b:
            assert u["elo"] == before_solo[sid]["elo"] + 35, (sid, dict(u), before_solo[sid])
        else:
            assert u["elo"] == before_solo[sid]["elo"] - 35, (sid, dict(u), before_solo[sid])
    print("losing duo pair: -50 on duo_pairs only; solo ELO of duo members untouched; lobby solos ±35: ok")

    # ---------- 6. Two duo pairs in one lobby: each pair moves independently ----------
    h10 = add_group(conn, 10, "TWO")
    ht1, ht2 = h10[:5], h10[5:]
    mid3 = match_admin.create_manual_match(
        conn, ht1, ht2, mode="duo", pair_key=ht1[0] + ":" + ht1[1] + "," + ht2[0] + ":" + ht2[1], state="active")
    rows3 = reg_rows(conn, mid3)
    assert rows3[ht1[0]]["queue_mode"] == "duo" and rows3[ht1[0]]["pair_key"] == ":".join(sorted([ht1[0], ht1[1]]))
    assert rows3[ht2[0]]["queue_mode"] == "duo" and rows3[ht2[0]]["pair_key"] == ":".join(sorted([ht2[0], ht2[1]]))
    assert all(rows3[x]["queue_mode"] == "solo" for x in ht1[2:] + ht2[2:])
    assert match_elo.verify_registration(conn, mid3) == []
    team_of3 = {sid: ("T1" if sid in ht1 else "T2") for sid in h10}
    server_result(conn, h, mid3, {"T1": 16, "T2": 8}, team_of3)
    win_pair = conn.execute("SELECT elo FROM duo_pairs WHERE a=? AND b=?", tuple(sorted([ht1[0], ht1[1]]))).fetchone()
    lose_pair = conn.execute("SELECT elo FROM duo_pairs WHERE a=? AND b=?", tuple(sorted([ht2[0], ht2[1]]))).fetchone()
    assert win_pair["elo"] == 1020 and lose_pair["elo"] == 950, (win_pair["elo"], lose_pair["elo"])
    for sid in h10:
        u = conn.execute("SELECT elo FROM users WHERE steamid64=?", (sid,)).fetchone()["elo"]
        if sid in (ht1[0], ht1[1], ht2[0], ht2[1]):
            assert u == 1000, (sid, u)
        elif sid in ht1[2:]:
            assert u == 1035, (sid, u)
        else:
            assert u == 965, (sid, u)
    print("two duo pairs in one lobby: each pair moves its own ladder; solos ±35; no crosstalk: ok")

    # ---------- 7. Draw: no ELO movement for duo pair or solos, history still recorded ----------
    d10 = add_group(conn, 10, "DRW")
    dt1, dt2 = d10[:5], d10[5:]
    mid4 = match_admin.create_manual_match(conn, dt1, dt2, mode="duo", pair_key=dt1[0] + ":" + dt1[1], state="active")
    conn.execute("INSERT INTO match_results (match_id,team,result,reported_by,created_at) VALUES (?, 'T1','D','server',?)", (mid4, now))
    conn.execute("INSERT INTO match_results (match_id,team,result,reported_by,created_at) VALUES (?, 'T2','D','server',?)", (mid4, now))
    for sid in d10:
        conn.execute(
            "UPDATE match_players SET result='D', confirmed=1 WHERE match_id=? AND steamid64=?", (mid4, sid))
    conn.commit()
    h.finalize_match(conn, mid4)
    dp = conn.execute("SELECT elo FROM duo_pairs WHERE a=? AND b=?", tuple(sorted([dt1[0], dt1[1]]))).fetchone()
    assert dp and dp["elo"] == 1000
    assert all(conn.execute("SELECT elo FROM users WHERE steamid64=?", (sid,)).fetchone()["elo"] == 1000 for sid in d10)
    hist4 = conn.execute("SELECT mode, COUNT(*) c FROM elo_history WHERE match_id=? GROUP BY mode ORDER BY mode", (mid4,)).fetchall()
    assert {r["mode"]: r["c"] for r in hist4} == {"duo": 2, "solo": 8}, [dict(r) for r in hist4]
    print("draw: duo pair 0 and solo 0, history recorded for all: ok")

    # ---------- 8. Tampered / incomplete registration is caught and cannot misapply ELO ----------
    v10 = add_group(conn, 10, "TMP")
    vt1, vt2 = v10[:5], v10[5:]
    vmid = match_admin.create_manual_match(conn, vt1, vt2, mode="duo", pair_key=vt1[0] + ":" + vt1[1], state="active")
    assert match_elo.verify_registration(conn, vmid) == []
    conn.execute("UPDATE match_players SET elo_win=999 WHERE match_id=? AND steamid64=?", (vmid, vt1[0]))
    conn.execute("UPDATE match_players SET elo_loss=5 WHERE match_id=? AND steamid64=?", (vmid, vt1[2]))
    bad = match_elo.verify_registration(conn, vmid)
    assert any(vt1[0] in x for x in bad) and any(vt1[2] in x for x in bad), bad
    team_ofv = {sid: ("T1" if sid in vt1 else "T2") for sid in v10}
    server_result(conn, h, vmid, {"T1": 16, "T2": 10}, team_ofv)
    vpair = conn.execute("SELECT elo FROM duo_pairs WHERE a=? AND b=?", tuple(sorted([vt1[0], vt1[1]]))).fetchone()
    assert vpair["elo"] == 1020, "tampered duo delta 999 must fall back to +20: " + str(vpair["elo"])
    v_users = {sid: conn.execute("SELECT elo FROM users WHERE steamid64=?", (sid,)).fetchone()["elo"] for sid in v10}
    assert v_users[vt1[0]] == 1000 and v_users[vt1[1]] == 1000
    assert v_users[vt1[2]] == 1035, "tampered loss delta must fall back to +35 win: " + str(v_users[vt1[2]])
    assert all(v_users[s] == 1035 for s in vt1[2:]) and all(v_users[s] == 965 for s in vt2)
    print("tampered deltas flagged by verify_registration and ignored at finalization: ok")

    # Incomplete duo registration: one half of the pair re-labelled solo before finalize.
    w10 = add_group(conn, 10, "INC")
    wt1, wt2 = w10[:5], w10[5:]
    wmid = match_admin.create_manual_match(conn, wt1, wt2, mode="duo", pair_key=wt1[0] + ":" + wt1[1], state="active")
    conn.execute("UPDATE match_players SET queue_mode='solo', pair_key='', elo_win=35, elo_loss=-35 WHERE match_id=? AND steamid64=?", (wmid, wt1[1]))
    bad = match_elo.verify_registration(conn, wmid)
    assert any("duo partner" in x for x in bad), bad
    team_ofw = {sid: ("T1" if sid in wt1 else "T2") for sid in w10}
    server_result(conn, h, wmid, {"T1": 16, "T2": 10}, team_ofw)
    # No duo_pairs row may be created for the broken pair; the lone duo-tagged player gets nothing.
    assert conn.execute("SELECT 1 FROM duo_pairs WHERE a=? AND b=?", tuple(sorted([wt1[0], wt1[1]]))).fetchone() is None
    w_users = {sid: conn.execute("SELECT elo FROM users WHERE steamid64=?", (sid,)).fetchone()["elo"] for sid in w10}
    assert w_users[wt1[0]] == 1000, "lone duo-tagged player must not move solo or duo ELO: " + str(w_users[wt1[0]])
    assert w_users[wt1[1]] == 1035, "re-labelled solo player moves solo +35"
    assert all(w_users[s] == 1035 for s in wt1[2:]) and all(w_users[s] == 965 for s in wt2)
    w_hist_duo = conn.execute("SELECT COUNT(*) FROM elo_history WHERE match_id=? AND mode='duo'", (wmid,)).fetchone()[0]
    assert w_hist_duo == 0
    print("incomplete duo registration: flagged pre-finalize, no duo ELO, no spill to lobby: ok")

    # ---------- 9. Legacy unregistered matches still finalize by old match-level rules ----------
    l_a, l_b = "76561198100090001", "76561198100090002"
    conn.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region,elo,peak_elo) VALUES (?,?,?,?,?,?, 'NA',1000,1000)", (l_a, 9101, "REG9101", "LegacyA", now, now))
    conn.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region,elo,peak_elo) VALUES (?,?,?,?,?,?, 'NA',1000,1000)", (l_b, 9102, "REG9102", "LegacyB", now, now))
    conn.execute("INSERT INTO matches (id,region,mode,pair_key,map,state,created_at) VALUES ('legacy-reg-duo','NA','duo',?,'Nuke','active',?)", (":".join(sorted([l_a, l_b])), now))
    for sid in (l_a, l_b):
        conn.execute("INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES ('legacy-reg-duo',?,'', 'W',1000,1000,1)", (sid,))
    conn.execute("INSERT INTO match_results (match_id,team,result,reported_by,created_at) VALUES ('legacy-reg-duo',?,'W','server',?)", (":".join(sorted([l_a, l_b])), now))
    conn.commit()
    h.finalize_match(conn, "legacy-reg-duo")
    lp = conn.execute("SELECT elo FROM duo_pairs WHERE a=? AND b=?", tuple(sorted([l_a, l_b]))).fetchone()
    assert lp and lp["elo"] == 1020, dict(lp) if lp else None
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (l_a,)).fetchone()["elo"] == 1000
    print("legacy unregistered duo pair still falls back to pair-only +20: ok")
    conn.commit()

# ---------- 10. Static wiring ----------
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


app_py = text("app.py")
for needle in ("def match_player_elo_mode", "def match_player_deltas", "duo_members_done", "match_player_elo_mode(r, match)",
               "match_player_deltas(members[0], \"duo\")", "match_player_deltas(r, \"solo\")", "Only a complete, registered two-player duo pair",
               "mp[\"pair_key\"] or \"\""):
    assert needle in app_py, "app.py missing registration wiring " + needle
assert 'if match["mode"] == "duo" and match["pair_key"] and ":" in match["pair_key"]:\n            a, b =' not in app_py, "old match-level duo ELO block still present"
mm_py = text("matchmaker.py")
for needle in ("from match_elo import register_match", 'register_match(conn, mid, "solo", "", [p["steamid64"] for p in players])'):
    assert needle in mm_py, "matchmaker.py missing " + needle
ma_py = text("match_admin.py")
for needle in ("from match_elo import plan_registration, register_match_elo", "plan = plan_registration(mode, pair_key, ids)",
               "register_match_elo(conn, mid, plan)", "canonical_pair"):
    assert needle in ma_py, "match_admin.py missing " + needle
me_py = text("match_elo.py")
for needle in ("def plan_registration", "def register_match_elo", "def register_match", "def verify_registration",
               "queue_mode", "elo_win", "elo_loss", "duo partner not registered"):
    assert needle in me_py, "match_elo.py missing " + needle
db_py = text("db.py")
for needle in ("queue_mode TEXT NOT NULL DEFAULT ''", "pair_key TEXT NOT NULL DEFAULT ''",
               "elo_win INTEGER NOT NULL DEFAULT 0", "elo_loss INTEGER NOT NULL DEFAULT 0",
               '"queue_mode": "TEXT NOT NULL DEFAULT \'\'"', '"elo_win": "INTEGER NOT NULL DEFAULT 0"'):
    assert needle in db_py, "db.py missing " + needle
print("pre-match registration static wiring: ok")
print("ELO REGISTRATION TEST: ALL PASS")
