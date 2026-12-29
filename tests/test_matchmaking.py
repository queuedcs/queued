import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import matchmaker  # noqa: E402

TMP = Path("/tmp/qmatchmakertest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()


def add_user(conn, n, elo):
    sid = "7656119800000" + str(1000 + n)
    conn.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,elo,peak_elo,region) VALUES (?,?,?,?,?,?,?,?, 'NA')",
                 (sid, n, "MMCODE" + str(n).zfill(2), "P" + str(n), now, now, elo, elo))
    return sid


def add_lobby(conn, n, sid, region="NA", mode="solo", guest=None):
    conn.execute("""INSERT INTO lobbies (id,code,region,mode,host,guest,state,map_prefs,host_ready,guest_ready,search_started_at,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,'finding','[]',1,0,?,?,?)""",
                 ("L" + str(n), "C" + str(n), region, mode, sid, guest, now + n, now + n, now + n))


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    for reg in ("NA", "EU", "ASIA"):
        conn.execute(
            "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
            "VALUES (?,?,?,'manual','','203.0.113.10:27015','127.0.0.1:27015','steam://connect/203.0.113.10:27015','online',20,?,?)",
            ("srv-mm" if reg == "NA" else "srv-mm-" + reg, "Test " + reg, reg, now, now),
        )
    for i in range(1, 21):
        add_user(conn, i, 1000 + i * 50)
    for i in range(1, 10):
        add_lobby(conn, i, "7656119800000" + str(1000 + i))
    conn.commit()
    print("9 players:", matchmaker.form_matches(conn))
    assert matchmaker.form_matches(conn) == []

    add_lobby(conn, 10, "76561198000001010")
    conn.commit()
    made = matchmaker.form_matches(conn)
    print("10 players:", made)
    assert len(made) == 1
    mid = made[0]
    reserved = conn.execute("SELECT server_id FROM matches WHERE id=?", (mid,)).fetchone()["server_id"]
    print("match reserved server:", reserved)
    assert reserved == "srv-mm"
    teams = conn.execute("SELECT team, COUNT(*) FROM match_players WHERE match_id=? GROUP BY team", (mid,)).fetchall()
    counts = {r[0]: r[1] for r in teams}
    elos = {r["team"]: r["s"] for r in conn.execute(
        """SELECT mp.team, SUM(u.elo) s FROM match_players mp JOIN users u ON u.steamid64=mp.steamid64
           WHERE mp.match_id=? GROUP BY mp.team""", (mid,))}
    found = conn.execute("SELECT COUNT(*) FROM lobbies WHERE state='found' AND match_id=?", (mid,)).fetchone()[0]
    print("teams:", counts, "elo sums:", elos, "lobbies:", found)
    assert counts == {"T1": 5, "T2": 5} and found == 10
    assert abs(elos["T1"] - elos["T2"]) <= 100
    print("no double match:", matchmaker.form_matches(conn))
    assert matchmaker.form_matches(conn) == []

    ids = ["7656119800000" + str(1000 + i) for i in range(1, 11)]
    for s in ids[:-1]:
        matchmaker.accept_match(conn, mid, s)
    state = conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()["state"]
    print("after 9 accepts:", state)
    assert state == "accepting"
    matchmaker.accept_match(conn, mid, ids[-1])
    state = conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()["state"]
    print("after 10 accepts:", state)
    assert state == "veto"

    for i in range(11, 16):
        add_lobby(conn, i, "7656119800000" + str(1000 + i), region="NA")
    for i in range(16, 21):
        add_lobby(conn, i, "7656119800000" + str(1000 + i), region="EU")
    conn.commit()
    print("5 NA + 5 EU:", matchmaker.form_matches(conn))
    assert matchmaker.form_matches(conn) == []
    conn.execute("UPDATE lobbies SET region='NA' WHERE state='finding'")
    conn.commit()
    print("finding NA solo:", conn.execute(
        "SELECT COUNT(*) FROM lobbies WHERE state='finding' AND region='NA' AND guest IS NULL AND mode='solo'"
    ).fetchone()[0])
    made2 = matchmaker.form_matches(conn)
    print("second match:", made2)
    assert len(made2) == 1
    m2 = made2[0]
    decliner = conn.execute("SELECT steamid64 FROM match_players WHERE match_id=? LIMIT 1", (m2,)).fetchone()["steamid64"]
    # A user who is not in the match cannot cancel it.
    outsider = conn.execute(
        "SELECT steamid64 FROM users WHERE steamid64 NOT IN (SELECT steamid64 FROM match_players WHERE match_id=?) LIMIT 1",
        (m2,),
    ).fetchone()["steamid64"]
    msg, code = matchmaker.decline_match(conn, m2, outsider)
    st_still = conn.execute("SELECT state FROM matches WHERE id=?", (m2,)).fetchone()["state"]
    print("outsider decline:", msg, code, "state", st_still)
    assert code == 403 and msg == "not in match" and st_still == "accepting"
    matchmaker.decline_match(conn, m2, decliner)
    st2 = conn.execute("SELECT state FROM matches WHERE id=?", (m2,)).fetchone()["state"]
    states = {r["state"]: r["c"] for r in conn.execute(
        "SELECT state, COUNT(*) c FROM lobbies WHERE state IN ('finding','waiting') GROUP BY state")}
    print("after decline:", st2, states)
    assert st2 == "cancelled" and states.get("finding") == 9 and states.get("waiting") == 1

    # All three playable regions stay separate: NA, EU, ASIA
    for i in range(21, 51):
        add_user(conn, i, 1000 + i * 10)
    for i in range(21, 31):
        add_lobby(conn, i, "7656119800000" + str(1000 + i), region="NA")
    for i in range(31, 41):
        add_lobby(conn, i, "7656119800000" + str(1000 + i), region="EU")
    for i in range(41, 51):
        add_lobby(conn, i, "7656119800000" + str(1000 + i), region="ASIA")
    conn.commit()
    made3 = matchmaker.form_matches(conn)
    regions3 = sorted(r["region"] for r in conn.execute(
        "SELECT region FROM matches WHERE id IN ({})".format(",".join("?" for _ in made3)), made3))
    print("NA / EU / ASIA:", made3, regions3)
    assert regions3 == ["ASIA", "EU", "NA"]

print("MATCHMAKING TEST: ALL PASS")
