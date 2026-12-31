"""Frame redesign: all avatar frames share a thin hairline outline with an inner
edge matching the frame color around the PFP, tuned per tier, with updated
catalog descriptions."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402

TMP = Path("/tmp/qframedesign")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()

css = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
db_src = (ROOT / "db.py").read_text(encoding="utf-8")

# 1. Shared thin outline geometry and clean PFP inset.
for needle in (
    "--avatar-r: 12px;",
    "--avatar-pad: 3px;",
    "--frame-fill: var(--panel-3);",
    "--frame-line: var(--accent);",
    "--frame-gap: var(--frame-line);",
    "border: 0; border-radius: var(--avatar-r);",
    "padding: var(--avatar-pad);",
    "box-shadow: 0 0 12px var(--frame-glow);",
    "border-radius: calc(var(--avatar-r) - var(--avatar-pad));",
    "linear-gradient(var(--frame-fill), var(--frame-fill)) content-box",
    "linear-gradient(var(--frame-gap), var(--frame-gap)) border-box",
    ".avatar-box:has(> img) { --frame-fill: var(--frame-gap); }",
    ".avatar-box.frame-corner:has(> img), .avatar-box.frame-aurora:has(> img) { --frame-fill: transparent; }",
):
    assert needle in css, "missing thin frame geometry: " + needle
for gone in (
    "background: var(--panel-3); border: 2px solid var(--accent); border-radius: 12px;",
    ".avatar-box.queue-pfp img { border-radius: 0; }",
    "border-width: 1px;",
    ".frame-ice { box-shadow: 0 0 0 3px var(--accent-soft)",
    "0 0 0 4px #e6edf7",
    "box-shadow: 0 0 0 1px rgba(4, 9, 17, .55);",
    "background: #070c14",
    "--frame-gap: #0a111b;",
    "border: 1.5px solid var(--frame-line);",
    "border-radius: calc(var(--avatar-r) - var(--avatar-pad) - 1.5px);",
    "--avatar-pad: 1.5px;",
    "--avatar-pad: 2px;",
):
    assert gone not in css, "old frame styling still present: " + gone

# 2. Every frame has a thin outline treatment and coherent per-frame tuning.
frames = {
    "frame-none", "frame-ice", "frame-corner", "frame-aurora", "frame-lumen-blue",
    "frame-lumen-ice", "frame-lumen-gold", "frame-lumen-steel", "frame-lumen-red",
    "frame-lumen-purple", "frame-lumen-green", "frame-lumen-amber", "frame-mono",
    "frame-void-glow", "frame-void", "frame-white", "frame-creator-smoke",
}
for fid in frames:
    assert (".avatar-box." + fid) in css, "missing redesigned frame selector: " + fid
for cid in (
    "frame-lumen-blue", "frame-lumen-ice", "frame-lumen-gold", "frame-lumen-steel",
    "frame-lumen-red", "frame-lumen-purple", "frame-lumen-green", "frame-lumen-amber",
):
    assert (".avatar-box." + cid) in css
for needle in (
    ".avatar-box.frame-corner {",
    ".avatar-box.frame-aurora {",
    ".avatar-box.frame-mono {",
    ".avatar-box.frame-void {",
    ".avatar-box.frame-void-glow {",
    ".avatar-box.frame-white {",
    ".avatar-box.frame-creator-smoke {",
    "--frame-line: rgb(var(--glow));",
    "background-size: auto, 300% 300%;",
    "background-size: auto, 280% 280%;",
    "@keyframes lumenPulse {",
    "@keyframes voidPulse {",
    "@keyframes holoShift {",
    "@keyframes auroraEdge {",
):
    assert needle in css, "missing frame redesign rule: " + needle

for old_pulse in ("0 0 8px rgba(var(--glow)", "0 0 16px rgba(var(--glow)", "0 0 8px rgba(0, 0, 0", "0 0 16px rgba(0, 0, 0"):
    assert old_pulse not in css, "frame glow pulse must keep a constant size: " + old_pulse

# 3. Reduced motion turns all frame animations off.
reduced_start = css.index("@media (prefers-reduced-motion: reduce) {\n  .avatar-box.frame-lumen-blue")
reduced = css[reduced_start:css.index("}", reduced_start) + 1]
for needle in (
    ".avatar-box.frame-lumen-blue", ".avatar-box.frame-void-glow",
    ".avatar-box.frame-corner", ".avatar-box.frame-aurora",
):
    assert needle in reduced, "reduced motion block missing " + needle

# 4. Creator profile no longer overrides the equipped frame with a thick ring.
assert ".profile-head.creator .avatar-box" not in css
official = css[css.index(".official-head .avatar-box {"):]
official = official[:official.index("}") + 1]
assert "--frame-line: var(--gold);" in official and "box-shadow: 0 0 0 2px" not in official

# 5. Catalog descriptions now describe the thin outline look and sync on startup.
for needle in (
    '"frame-none", "Standard Issue", "frame", "free", 0, "Clean blue thin outline"',
    '"frame-corner", "Holo Edge", "frame", "free", 0, "Thin shifting holographic outline"',
    '"frame-aurora", "Aurora Edge", "frame", "paid", 299, "Thin animated ice light outline"',
    '"frame-lumen-gold", "Lumen Gold", "frame", "paid", 299, "Thin warm gold outline with a soft glow"',
    '"frame-creator-smoke", "Creator Smoke", "frame", "creator", 0, "Creator only thin gold outline"',
    "UPDATE cosmetics SET description=? WHERE id=? AND kind='frame'",
):
    assert needle in db_src, "db.py missing frame description update: " + needle
for old in (
    "Pulsing blue light frame", "Cool ice-white glow frame", "Warm gold glow frame",
    "Clean steel glow frame", "Creator-only drifting smoke overlay", "All-black frame",
    "All-white frame", "Sharp black-and-white edge", "Clean blue edge", "Glowing ice border",
    "Shifting holographic edge", "Animated ice-light avatar frame",
):
    assert old not in db_src, "old frame description still in db.py: " + old

# 6. Startup sync updates existing catalog descriptions without touching prices.
with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    conn.execute(
        "INSERT INTO cosmetics (id,name,kind,tier,price_cents,description,css_value,sort_order,active) "
        "VALUES ('frame-lumen-gold','Lumen Gold','frame','paid',299,'Warm gold glow frame','frame-lumen-gold',35,1)"
    )
    conn.commit()
db.init_db()
with db.connect() as conn:
    row = conn.execute(
        "SELECT description,tier,price_cents,active FROM cosmetics WHERE id='frame-lumen-gold'"
    ).fetchone()
    assert row["description"] == "Thin warm gold outline with a soft glow", dict(row)
    assert row["tier"] == "paid" and row["price_cents"] == 299 and row["active"] == 1
    creator = conn.execute("SELECT description FROM cosmetics WHERE id='frame-creator-smoke'").fetchone()
    assert creator["description"] == "Creator only thin gold outline"
    old = conn.execute("SELECT COUNT(*) FROM cosmetics WHERE kind='frame' AND description LIKE '%light frame%'").fetchone()[0]
    assert old == 0
print("FRAME DESIGN TEST: ALL PASS")
