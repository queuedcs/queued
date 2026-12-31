"""Support ticket threads: owner/staff replies, internal notes, status/priority, player visibility."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import db  # noqa: E402

TMP = Path("/tmp/qticketreplytest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
app.ATTACH_DIR = TMP / "attachments"
app.ATTACH_DIR.mkdir(parents=True, exist_ok=True)
now = db.now()

CREATOR = "76561199879732403"
STAFF = "76561198811753514"
PLAYER = "76561198000095001"
OTHER = "76561198000095002"
app.CFG["CREATOR_STEAMID64"] = CREATOR
app.CFG["STAFF_STEAMID64"] = STAFF
captured = {}


def api_get(uid, path):
    captured.clear()
    h = object.__new__(app.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 12345)
    h.current_user = lambda conn: (uid, "tok")
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
    h.api_get(path, {})
    return captured.get("status"), captured.get("obj")


def call(method, *args):
    captured.clear()
    h = object.__new__(app.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 12345)
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
    getattr(h, method)(*args)
    return captured.get("status"), captured.get("obj")


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    for i, (sid, name) in enumerate(((CREATOR, "Owner"), (STAFF, "Milky"), (PLAYER, "Player One"), (OTHER, "Other Player")), 1):
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region) "
            "VALUES (?,?,?,?,?,?, 'NA')",
            (sid, i, f"TKT{i:05d}", name, now, now),
        )
    conn.commit()

    # Existing-ticket migration backfills updated_at/priority and reply table exists.
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(tickets)")}
    assert {"priority", "updated_at"}.issubset(cols)
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='ticket_replies'").fetchone()[0] == 1

    # Player opens a ticket.
    saved_mail = app.support_ticket_mail
    app.support_ticket_mail = lambda *a: True
    try:
        orig_mail = app.send_ticket_mail
        app.send_ticket_mail = lambda *a: True
        try:
            st, obj = call("create_ticket", conn, PLAYER, {
                "subject": "Missing purchase",
                "body": "I bought the gold frame but it is not showing.",
                "attachments": [],
            })
        finally:
            app.send_ticket_mail = orig_mail
    finally:
        app.support_ticket_mail = saved_mail
    assert st == 200 and obj.get("ok") and obj.get("id")
    tid = obj["id"]
    row = conn.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
    assert row["status"] == "open" and row["priority"] == "normal" and row["updated_at"] >= row["created_at"]

    # Other player cannot see or reply to someone else's ticket.
    st, data = api_get(OTHER, "/api/tickets")
    assert st == 200 and data["tickets"] == []
    st, obj = call("ticket_reply", conn, OTHER, tid, {"body": "sneaky"})
    assert st == 403

    # Player validates empty reply; valid reply stores thread entry and bumps updated_at.
    st, obj = call("ticket_reply", conn, PLAYER, tid, {"body": "   "})
    assert st == 400
    st, obj = call("ticket_reply", conn, PLAYER, tid, {"body": "Any update on this?"})
    assert st == 200 and obj.get("ok") and obj.get("status") == "open"
    assert conn.execute("SELECT COUNT(*) FROM ticket_replies WHERE ticket_id=?", (tid,)).fetchone()[0] == 1

    # Owner replies publicly: saved, visible to player, status becomes answered.
    st, obj = call("ticket_reply", conn, CREATOR, tid, {"body": "Checking your purchase now."})
    print("owner reply:", st, obj)
    assert st == 200 and obj.get("status") == "answered" and obj.get("internal") is False
    st, data = api_get(PLAYER, "/api/tickets")
    t = data["tickets"][0]
    assert t["status"] == "answered" and len(t["replies"]) == 2
    assert [r["body"] for r in t["replies"]] == ["Any update on this?", "Checking your purchase now."]
    assert t["replies"][1]["isStaff"] is True

    # Internal staff note is stored and visible to staff/owner, hidden from player.
    st, obj = call("ticket_reply", conn, STAFF, tid, {"body": "Internal: verify Stripe event first.", "internal": True})
    assert st == 200 and obj.get("internal") is True and obj.get("status") == "answered"
    st, data_staff = api_get(STAFF, "/api/tickets")
    assert len(data_staff["tickets"][0]["replies"]) == 3
    assert data_staff["tickets"][0]["replies"][2]["isInternal"] is True
    st, data_player = api_get(PLAYER, "/api/tickets")
    assert len(data_player["tickets"][0]["replies"]) == 2
    assert all(not r["isInternal"] for r in data_player["tickets"][0]["replies"])
    # Player requesting internal=true is treated as a normal public reply.
    st, obj = call("ticket_reply", conn, PLAYER, tid, {"body": "Thanks, waiting.", "internal": True})
    assert st == 200 and obj.get("internal") is False and obj.get("status") == "open"
    print("public replies + internal notes + reopen on player reply: ok")

    # Status/priority only owner/staff; validates values.
    st, obj = call("ticket_status", conn, PLAYER, tid, {"status": "resolved"})
    assert st == 403
    st, obj = call("ticket_status", conn, CREATOR, tid, {"status": "bogus"})
    assert st == 400
    st, obj = call("ticket_status", conn, CREATOR, tid, {"status": "in_progress", "priority": "high"})
    assert st == 200 and obj["status"] == "in_progress" and obj["priority"] == "high"
    st, obj = call("ticket_status", conn, STAFF, tid, {"status": "resolved", "priority": "urgent"})
    assert st == 200 and obj["status"] == "resolved" and obj["priority"] == "urgent"
    conn.execute("UPDATE tickets SET status='resolved' WHERE id=?", (tid,))
    conn.commit()
    # Player reply on resolved ticket reopens it.
    st, obj = call("ticket_reply", conn, PLAYER, tid, {"body": "It happened again."})
    assert st == 200 and obj["status"] == "open"
    # Staff public reply on open ticket marks answered.
    st, obj = call("ticket_reply", conn, STAFF, tid, {"body": "We are on it."})
    assert st == 200 and obj["status"] == "answered"
    # Audit trail recorded.
    actions = [r["action"] for r in conn.execute("SELECT action FROM audit_log WHERE detail LIKE ? ORDER BY id", (tid + "%",))]
    assert "ticket-reply" in actions and "ticket-note" in actions and "ticket-status" in actions, actions
    print("ticket status/priority permissions + reply state machine: ok")

# Static wiring checks.
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


app_py = text("app.py")
for needle in (
    "TICKET_STATUSES", "TICKET_PRIORITIES", "def ticket_replies_for",
    "def ticket_reply", "def ticket_status",
    'path.startswith("/api/tickets/") and path.endswith("/reply")',
    'path.startswith("/api/tickets/") and path.endswith("/status")',
    "ticket-note", "ticket-status",
):
    assert needle in app_py, "app.py missing ticket thread wiring " + needle
db_py = text("db.py")
for needle in ("CREATE TABLE IF NOT EXISTS ticket_replies", "priority TEXT NOT NULL DEFAULT 'normal'",
               "updated_at INTEGER NOT NULL DEFAULT 0", "idx_ticket_replies_ticket",
               'ALTER TABLE tickets ADD COLUMN priority', 'ALTER TABLE tickets ADD COLUMN updated_at'):
    assert needle in db_py, "db.py missing ticket thread schema " + needle
support_js = text("static/js/support.js")
for needle in ("ticket-thread", "ticket-reply", "ticket-reply-form", "statusLabel",
               "/api/tickets/' + encodeURIComponent(form.dataset.ticket) + '/reply",
               "Reply sent", "Queued Support"):
    assert needle in support_js, "support.js missing ticket reply thread " + needle
css = text("static/css/app.css")
for needle in (".ticket-thread", ".ticket-reply", ".ticket-reply.staff", ".ticket-reply-form"):
    assert needle in css, "app.css missing ticket thread style " + needle
support_html = text("static/support.html")
assert '<textarea id="ticket-subject" name="subject" rows="2" maxlength="120" required placeholder="What happened?"></textarea>' in support_html
assert '<input name="subject"' not in support_html
assert '<div class="ticket-submit-row"><button class="btn btn-primary" type="submit">Submit ticket</button></div>' in support_html
for needle in (".ticket-submit-row { display: flex; justify-content: center; }",
               ".ticket-reply-form { display: flex; flex-direction: column; align-items: center; gap: 6px; margin-top: 8px; }"):
    assert needle in css, "app.css missing centered support form style " + needle
# Photos / screenshots upload: centered copy + styled Choose files button outside any boxed container.
for needle in ('class="field ticket-photos-field"', 'id="ticket-file-btn"', '>No file chosen</span>',
               'PNG, JPEG, WebP or GIF · max 3 MB each', 'id="ticket-files" type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple hidden>'):
    assert needle in support_html, "support.html missing centered attachment upload markup " + needle
for needle in ("ticket-file-btn", ".click()", "ticket-file-name", "'No file chosen'", "' image selected'", "' images selected'"):
    assert needle in support_js, "support.js missing attachment upload wiring " + needle
for needle in (".ticket-photos-field { align-items: center; text-align: center; }",
               ".ticket-file-row { display: flex; align-items: center; justify-content: center;",
               ".ticket-file-btn {", ".ticket-file-btn:hover {", ".ticket-file-name {", ".ticket-file-hint { text-align: center; }"):
    assert needle in css, "app.css missing centered attachment upload style " + needle
print("ticket communication portal static wiring: ok")
print("TICKET REPLIES TEST: ALL PASS")
