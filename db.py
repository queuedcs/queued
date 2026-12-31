"""SQLite storage for Queued. Every row is real platform data; no fake seed data."""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from config import DB_FILE, DATA, OWNER

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS users (
    steamid64 TEXT PRIMARY KEY,
    qid INTEGER UNIQUE,
    invite_code TEXT UNIQUE,
    invited_by TEXT,
    vanity TEXT UNIQUE,
    display_name TEXT NOT NULL DEFAULT '',
    custom_name INTEGER NOT NULL DEFAULT 0,
    avatar TEXT NOT NULL DEFAULT '',
    custom_avatar INTEGER NOT NULL DEFAULT 0,
    country TEXT NOT NULL DEFAULT '',
    steam_profile_url TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    accent TEXT NOT NULL DEFAULT '#7fb6f0',
    background TEXT NOT NULL DEFAULT 'bg-grid',
    frame TEXT NOT NULL DEFAULT 'frame-none',
    badge TEXT NOT NULL DEFAULT 'badge-first',
    theme TEXT NOT NULL DEFAULT 'dark',
    socials TEXT NOT NULL DEFAULT '{}',
    show_rip INTEGER NOT NULL DEFAULT 1,
    show_stats INTEGER NOT NULL DEFAULT 1,
    elo INTEGER NOT NULL DEFAULT 3500,
    peak_elo INTEGER NOT NULL DEFAULT 3500,
    region TEXT NOT NULL DEFAULT 'NA',
    membership TEXT NOT NULL DEFAULT 'free',
    membership_expires_at INTEGER NOT NULL DEFAULT 0,
    readied_at INTEGER NOT NULL DEFAULT 0,
    mic_volume INTEGER NOT NULL DEFAULT 100,
    output_volume INTEGER NOT NULL DEFAULT 100,
    created_at INTEGER NOT NULL,
    last_seen_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    steamid64 TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS lobbies (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    region TEXT NOT NULL,
    mode TEXT NOT NULL,
    host TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    guest TEXT,
    state TEXT NOT NULL DEFAULT 'waiting',
    map_prefs TEXT NOT NULL DEFAULT '[]',
    host_ready INTEGER NOT NULL DEFAULT 0,
    guest_ready INTEGER NOT NULL DEFAULT 0,
    search_started_at INTEGER,
    match_id TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS matches (
    id TEXT PRIMARY KEY,
    region TEXT NOT NULL,
    mode TEXT NOT NULL,
    pair_key TEXT NOT NULL DEFAULT '',
    map TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'scheduled',
    server_addr TEXT NOT NULL DEFAULT '',
    connect_url TEXT NOT NULL DEFAULT '',
    winner TEXT NOT NULL DEFAULT '',
    lobby_id TEXT,
    server_id TEXT NOT NULL DEFAULT '',
    accept_deadline INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    ended_at INTEGER,
    provider_server_id TEXT NOT NULL DEFAULT '',
    provider_match_id TEXT NOT NULL DEFAULT '',
    provision_state TEXT NOT NULL DEFAULT '',
    provision_error TEXT NOT NULL DEFAULT '',
    provision_updated_at INTEGER NOT NULL DEFAULT 0,
    cancel_reason TEXT NOT NULL DEFAULT '',
    veto_deadline INTEGER NOT NULL DEFAULT 0,
    active_deadline INTEGER NOT NULL DEFAULT 0,
    location TEXT NOT NULL DEFAULT '',
    t_start_team TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS servers (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'manual',
    provider_ref TEXT NOT NULL DEFAULT '',
    addr TEXT NOT NULL DEFAULT '',
    rcon_addr TEXT NOT NULL DEFAULT '',
    connect_url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'online',
    max_matches INTEGER NOT NULL DEFAULT 1,
    last_seen_at INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS server_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    processed INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS duo_pairs (
    a TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    b TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    elo INTEGER NOT NULL DEFAULT 3500,
    peak_elo INTEGER NOT NULL DEFAULT 3500,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (a, b),
    CHECK (a < b)
);

CREATE TABLE IF NOT EXISTS voice_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_sid TEXT NOT NULL,
    to_sid TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    from_session TEXT NOT NULL DEFAULT '',
    to_session TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS voice_sessions (
    steamid64 TEXT PRIMARY KEY,
    session TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS voice_mutes (
    muter TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    muted TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (muter, muted)
);

CREATE TABLE IF NOT EXISTS player_blocks (
    blocker TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    blocked TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (blocker, blocked),
    CHECK (blocker <> blocked)
);

CREATE TABLE IF NOT EXISTS match_veto (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    steamid64 TEXT NOT NULL,
    team TEXT NOT NULL,
    action TEXT NOT NULL DEFAULT 'ban',
    map TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS user_pings (
    steamid64 TEXT NOT NULL,
    region TEXT NOT NULL,
    location TEXT NOT NULL,
    ping_ms INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (steamid64, region, location)
);

CREATE TABLE IF NOT EXISTS match_results (
    match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    team TEXT NOT NULL,
    result TEXT NOT NULL,
    reported_by TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (match_id, team)
);

CREATE TABLE IF NOT EXISTS openid_nonces (
    nonce TEXT PRIMARY KEY,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS subscription_history (
    stripe_subscription_id TEXT PRIMARY KEY,
    steamid64 TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '',
    current_period_end INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS subscription_invoices (
    invoice_id TEXT PRIMARY KEY,
    subscription_id TEXT NOT NULL,
    steamid64 TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS match_players (
    match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    steamid64 TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    team TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '',
    elo_before INTEGER NOT NULL DEFAULT 3500,
    elo_after INTEGER NOT NULL DEFAULT 3500,
    kills INTEGER NOT NULL DEFAULT 0,
    deaths INTEGER NOT NULL DEFAULT 0,
    assists INTEGER NOT NULL DEFAULT 0,
    adr REAL NOT NULL DEFAULT 0,
    hs_pct REAL NOT NULL DEFAULT 0,
    kast REAL NOT NULL DEFAULT 0,
    rating REAL NOT NULL DEFAULT 0,
    kast_known INTEGER NOT NULL DEFAULT 1,
    rating_known INTEGER NOT NULL DEFAULT 1,
    confirmed INTEGER NOT NULL DEFAULT 0,
    accepted INTEGER NOT NULL DEFAULT 0,
    queue_mode TEXT NOT NULL DEFAULT '',
    pair_key TEXT NOT NULL DEFAULT '',
    elo_win INTEGER NOT NULL DEFAULT 0,
    elo_loss INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (match_id, steamid64)
);

CREATE TABLE IF NOT EXISTS elo_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    steamid64 TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    match_id TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'solo',
    pair_key TEXT NOT NULL DEFAULT '',
    elo INTEGER NOT NULL,
    recorded_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS cosmetics (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    tier TEXT NOT NULL DEFAULT 'free',
    price_cents INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    css_value TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS user_cosmetics (
    steamid64 TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    cosmetic_id TEXT NOT NULL REFERENCES cosmetics(id) ON DELETE CASCADE,
    acquired_at INTEGER NOT NULL,
    source TEXT NOT NULL DEFAULT 'stripe',
    source_ref TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (steamid64, cosmetic_id)
);

CREATE TABLE IF NOT EXISTS stripe_events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    payment_key TEXT,
    amount_cents INTEGER NOT NULL DEFAULT 0,
    product TEXT NOT NULL DEFAULT '',
    steamid64 TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);

-- Durable links from Stripe payment objects to the user/subscription they paid for.
CREATE TABLE IF NOT EXISTS stripe_payment_refs (
    ref_key TEXT PRIMARY KEY,
    steamid64 TEXT NOT NULL DEFAULT '',
    subscription_id TEXT NOT NULL DEFAULT '',
    product TEXT NOT NULL DEFAULT '',
    amount_cents INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

-- Refunds/disputes are persisted even when they arrive before fulfillment.
CREATE TABLE IF NOT EXISTS stripe_payment_holds (
    hold_key TEXT PRIMARY KEY,
    hold_type TEXT NOT NULL DEFAULT 'refund',
    charge_id TEXT NOT NULL DEFAULT '',
    payment_intent TEXT NOT NULL DEFAULT '',
    invoice_id TEXT NOT NULL DEFAULT '',
    subscription_id TEXT NOT NULL DEFAULT '',
    checkout_id TEXT NOT NULL DEFAULT '',
    steamid64 TEXT NOT NULL DEFAULT '',
    customer_id TEXT NOT NULL DEFAULT '',
    product TEXT NOT NULL DEFAULT '',
    amount_cents INTEGER NOT NULL DEFAULT 0,
    full_refund INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open',
    applied_to TEXT NOT NULL DEFAULT '',
    event_id TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS subscriptions (
    stripe_subscription_id TEXT PRIMARY KEY,
    steamid64 TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    stripe_customer_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'inactive',
    current_period_end INTEGER NOT NULL DEFAULT 0,
    paid_seconds INTEGER NOT NULL DEFAULT 0,
    last_active_at INTEGER NOT NULL DEFAULT 0,
    first_paid_at INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY,
    steamid64 TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    priority TEXT NOT NULL DEFAULT 'normal',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ticket_replies (
    id TEXT PRIMARY KEY,
    ticket_id TEXT NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    steamid64 TEXT NOT NULL,
    body TEXT NOT NULL,
    is_staff INTEGER NOT NULL DEFAULT 0,
    is_internal INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS rip_cache (
    steamid64 TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    fetched_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS friends (
    a TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    b TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending',
    requested_by TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (a, b),
    CHECK (a < b)
);

CREATE TABLE IF NOT EXISTS lobby_invites (
    id TEXT PRIMARY KEY,
    lobby_id TEXT NOT NULL REFERENCES lobbies(id) ON DELETE CASCADE,
    from_sid TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    to_sid TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at INTEGER NOT NULL,
    responded_at INTEGER
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    from_sid TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    to_sid TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    body TEXT NOT NULL,
    read_at INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS ticket_attachments (
    id TEXT PRIMARY KEY,
    ticket_id TEXT NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    steamid64 TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL,
    size INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS forum_threads (
    id TEXT PRIMARY KEY,
    steamid64 TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    category TEXT NOT NULL DEFAULT 'general',
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    locked INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS forum_posts (
    id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL REFERENCES forum_threads(id) ON DELETE CASCADE,
    steamid64 TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    body TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_backgrounds (
    id TEXT PRIMARY KEY,
    steamid64 TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL,
    size INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS reputation (
    rater TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    target TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
    stars INTEGER NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (rater, target),
    CHECK (rater <> target),
    CHECK (stars BETWEEN 1 AND 5)
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);

-- Limited-use, optionally expiring beta access codes (created in Owner Console).
CREATE TABLE IF NOT EXISTS beta_access_codes (
    code TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    max_uses INTEGER NOT NULL DEFAULT 10,
    uses INTEGER NOT NULL DEFAULT 0,
    expires_at INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    last_used_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS beta_code_redemptions (
    steamid64 TEXT PRIMARY KEY REFERENCES users(steamid64) ON DELETE CASCADE,
    code TEXT NOT NULL,
    redeemed_at INTEGER NOT NULL
);

-- Public RSVPs submitted from /beta; visible only in the private Owner Console.
CREATE TABLE IF NOT EXISTS beta_signups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    steam_name TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '',
    window_key TEXT NOT NULL DEFAULT '',
    timezone TEXT NOT NULL DEFAULT '',
    has_gear INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    user_steamid64 TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_stripe_payment_key
    ON stripe_events(payment_key) WHERE payment_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions(steamid64);
CREATE INDEX IF NOT EXISTS idx_subscriptions_customer ON subscriptions(stripe_customer_id);
CREATE INDEX IF NOT EXISTS idx_stripe_refs_sub ON stripe_payment_refs(subscription_id);
CREATE INDEX IF NOT EXISTS idx_stripe_holds_charge ON stripe_payment_holds(charge_id);
CREATE INDEX IF NOT EXISTS idx_stripe_holds_pi ON stripe_payment_holds(payment_intent);
CREATE INDEX IF NOT EXISTS idx_stripe_holds_invoice ON stripe_payment_holds(invoice_id);
CREATE INDEX IF NOT EXISTS idx_stripe_holds_sub ON stripe_payment_holds(subscription_id);
CREATE INDEX IF NOT EXISTS idx_stripe_holds_steamid ON stripe_payment_holds(steamid64);
CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_lobbies_state ON lobbies(state, region, mode);
CREATE INDEX IF NOT EXISTS idx_elo_history_user ON elo_history(steamid64, recorded_at);
CREATE INDEX IF NOT EXISTS idx_match_players_user ON match_players(steamid64);
CREATE INDEX IF NOT EXISTS idx_messages_pair ON messages(from_sid, to_sid, created_at);
CREATE INDEX IF NOT EXISTS idx_forum_posts_thread ON forum_posts(thread_id, created_at);
CREATE INDEX IF NOT EXISTS idx_friends_status ON friends(status);
CREATE INDEX IF NOT EXISTS idx_player_blocks_blocked ON player_blocks(blocked);
CREATE INDEX IF NOT EXISTS idx_reputation_target ON reputation(target);
CREATE INDEX IF NOT EXISTS idx_ticket_replies_ticket ON ticket_replies(ticket_id, created_at);
CREATE INDEX IF NOT EXISTS idx_subscription_history_user ON subscription_history(steamid64);
CREATE INDEX IF NOT EXISTS idx_profile_backgrounds_user ON profile_backgrounds(steamid64, created_at);
CREATE INDEX IF NOT EXISTS idx_beta_code_redemptions_code ON beta_code_redemptions(code);
CREATE INDEX IF NOT EXISTS idx_beta_signups_created ON beta_signups(created_at);

"""

# Free cosmetics are built into the platform; paid ones unlock only via verified
# Stripe webhook events. No prices are invented here until owner sets products.
DEFAULT_COSMETICS = [
    ("bg-grid", "Tactical Grid", "background", "free", 0, "Standard blue grid", "bg-grid", 1),
    ("bg-vector", "Vector Sweep", "background", "free", 0, "Diagonal blue sweep", "bg-vector", 2),
    ("bg-deep", "Deep Space", "background", "free", 0, "Midnight navy", "bg-deep", 3),
    ("bg-gilded", "Gilded Grid", "background", "free", 0, "Gold-lit tactical grid with warm shimmer", "bg-gilded", 4),
    ("bg-amber", "Amber Forge", "background", "free", 0, "Deep amber beams and golden glow", "bg-amber", 5),
    ("frame-none", "Standard Issue", "frame", "free", 0, "Clean blue thin outline", "frame-none", 10),
    ("frame-ice", "Ice Halo", "frame", "free", 0, "Thin ice blue outline with a soft halo", "frame-ice", 11),
    ("frame-corner", "Holo Edge", "frame", "free", 0, "Thin shifting holographic outline", "frame-corner", 12),
    ("badge-first", "First Blood", "badge", "free", 0, "Played your first Queued match", "badge-first", 21),
    ("badge-veteran", "Lone Wolf", "badge", "free", 0, "Complete 25 platform matches", "badge-veteran", 22),
    ("badge-elo-eater", "Elo Eater", "badge", "paid", 199, "Paid-only gold badge with a shining swipe", "badge-elo-eater", 24),
    ("bg-pulse", "Pulse Grid", "background", "free", 0, "Animated blue pulse banner", "bg-pulse", 30),
    ("bg-nebula", "Nebula Drift", "background", "paid", 99, "Deep violet nebula with drifting starlight", "bg-nebula", 31),
    ("bg-gold-pulse", "Gold Pulse", "background", "free", 0, "Pulsing gold grid with warm glow", "bg-gold-pulse", 32),
    ("frame-aurora", "Aurora Edge", "frame", "paid", 299, "Thin animated ice light outline", "frame-aurora", 31),
    ("badge-founder", "Founder", "badge", "free", 0, "Early Queued supporter badge", "badge-founder", 32),
    ("frame-lumen-blue", "Lumen Blue", "frame", "paid", 199, "Thin blue outline with a soft pulse", "frame-lumen-blue", 33),
    ("frame-lumen-ice", "Lumen Ice", "frame", "paid", 199, "Thin ice white outline with a cool glow", "frame-lumen-ice", 34),
    ("frame-lumen-gold", "Lumen Gold", "frame", "paid", 299, "Thin warm gold outline with a soft glow", "frame-lumen-gold", 35),
    ("frame-lumen-steel", "Lumen Steel", "frame", "paid", 99, "Thin steel outline with a clean glow", "frame-lumen-steel", 36),
    ("frame-creator-smoke", "Creator Smoke", "frame", "creator", 0, "Creator only thin gold outline", "frame-creator-smoke", 37),
    ("frame-lumen-red", "Lumen Red", "frame", "paid", 199, "Thin red outline with a soft pulse", "frame-lumen-red", 38),
    ("frame-lumen-purple", "Lumen Violet", "frame", "paid", 199, "Thin violet outline with a soft pulse", "frame-lumen-purple", 39),
    ("frame-lumen-green", "Lumen Green", "frame", "paid", 99, "Thin green outline with a soft pulse", "frame-lumen-green", 40),
    ("frame-lumen-amber", "Lumen Amber", "frame", "paid", 99, "Thin amber outline with a soft pulse", "frame-lumen-amber", 41),
    ("frame-mono", "Monochrome", "frame", "paid", 299, "Thin monochrome outline with a sharp edge", "frame-mono", 42),
    ("frame-void-glow", "Void Glow", "frame", "paid", 99, "Thin black outline with a dark glow", "frame-void-glow", 43),
    ("frame-void", "Void", "frame", "paid", 99, "Thin solid black outline", "frame-void", 44),
    ("frame-white", "Whiteout", "frame", "paid", 99, "Thin crisp white outline", "frame-white", 45),
]


def migrate(conn) -> None:
    """Add new columns to existing databases without touching or deleting real rows."""
    existing = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    additions = {
        "qid": "INTEGER",
        "invite_code": "TEXT",
        "invited_by": "TEXT",
        "custom_name": "INTEGER NOT NULL DEFAULT 0",
        "custom_avatar": "INTEGER NOT NULL DEFAULT 0",
        "discord_id": "TEXT",
        "discord_name": "TEXT",
        "discord_linked_at": "INTEGER NOT NULL DEFAULT 0",
        "mic_mode": "TEXT NOT NULL DEFAULT 'open'",
        "ptt_key": "TEXT NOT NULL DEFAULT 'KeyV'",
        "mic_device": "TEXT NOT NULL DEFAULT ''",
        "audio_output": "TEXT NOT NULL DEFAULT ''",
        "readied_at": "INTEGER NOT NULL DEFAULT 0",
        "mic_volume": "INTEGER NOT NULL DEFAULT 100",
        "output_volume": "INTEGER NOT NULL DEFAULT 100",
    }
    for col, decl in additions.items():
        if col not in existing:
            conn.execute(f"ALTER TABLE users ADD COLUMN {col} {decl}")
    # Backfill vouch eligibility from real queue history: a player who has been
    # marked ready in a lobby or has finished a match has readied up before.
    conn.execute(
        """UPDATE users SET readied_at = COALESCE(
               (SELECT MAX(l.updated_at) FROM lobbies l
                 WHERE (l.host = users.steamid64 AND l.host_ready = 1)
                    OR (l.guest = users.steamid64 AND l.guest_ready = 1)),
               (SELECT MAX(COALESCE(m.ended_at, m.created_at))
                  FROM match_players mp JOIN matches m ON m.id = mp.match_id
                 WHERE mp.steamid64 = users.steamid64 AND m.state = 'finished'),
               0)
           WHERE readied_at = 0"""
    )
    sub_info = conn.execute("PRAGMA table_info(subscriptions)").fetchall()
    sub_pk = {r["name"] for r in sub_info if r["pk"]}
    sub_cols = {r["name"] for r in sub_info}
    if "steamid64" in sub_pk or "stripe_subscription_id" not in sub_pk:
        # Migrate subscriptions keyed by user to subscriptions keyed by Stripe
        # subscription id, preserving every real row without losing tenure.
        conn.execute("ALTER TABLE subscriptions RENAME TO subscriptions_old")
        conn.execute(
            """CREATE TABLE subscriptions (
                   stripe_subscription_id TEXT PRIMARY KEY,
                   steamid64 TEXT NOT NULL REFERENCES users(steamid64) ON DELETE CASCADE,
                   stripe_customer_id TEXT NOT NULL DEFAULT '',
                   status TEXT NOT NULL DEFAULT 'inactive',
                   current_period_end INTEGER NOT NULL DEFAULT 0,
                   paid_seconds INTEGER NOT NULL DEFAULT 0,
                   last_active_at INTEGER NOT NULL DEFAULT 0,
                   first_paid_at INTEGER NOT NULL DEFAULT 0,
                   updated_at INTEGER NOT NULL
               )"""
        )
        legacy_cols = {r["name"] for r in conn.execute("PRAGMA table_info(subscriptions_old)")}
        old = conn.execute("SELECT * FROM subscriptions_old").fetchall()
        for r in old:
            key = r["stripe_subscription_id"] or ("legacy:" + r["steamid64"])
            conn.execute(
                """INSERT OR IGNORE INTO subscriptions
                   (stripe_subscription_id, steamid64, stripe_customer_id, status, current_period_end,
                    paid_seconds, last_active_at, first_paid_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    key, r["steamid64"], r["stripe_customer_id"] if "stripe_customer_id" in legacy_cols else "",
                    r["status"], r["current_period_end"] if "current_period_end" in legacy_cols else 0,
                    r["paid_seconds"] if "paid_seconds" in legacy_cols else 0,
                    r["last_active_at"] if "last_active_at" in legacy_cols else 0,
                    r["first_paid_at"] if "first_paid_at" in legacy_cols else 0,
                    r["updated_at"] if "updated_at" in legacy_cols else 0,
                ),
            )
            if r["stripe_subscription_id"]:
                conn.execute(
                    """INSERT OR IGNORE INTO subscription_history
                       (stripe_subscription_id, steamid64, status, current_period_end, updated_at)
                       VALUES (?,?,?,?,?)""",
                    (key, r["steamid64"], r["status"], r["current_period_end"] if "current_period_end" in legacy_cols else 0,
                     r["updated_at"] if "updated_at" in legacy_cols else 0),
                )
        conn.execute("DROP TABLE subscriptions_old")
    else:
        for col, decl in {
            "paid_seconds": "INTEGER NOT NULL DEFAULT 0",
            "last_active_at": "INTEGER NOT NULL DEFAULT 0",
            "first_paid_at": "INTEGER NOT NULL DEFAULT 0",
        }.items():
            if col not in sub_cols:
                conn.execute(f"ALTER TABLE subscriptions ADD COLUMN {col} {decl}")
    match_cols = {r["name"] for r in conn.execute("PRAGMA table_info(matches)")}
    if "pair_key" not in match_cols:
        conn.execute("ALTER TABLE matches ADD COLUMN pair_key TEXT NOT NULL DEFAULT ''")
    if "server_id" not in match_cols:
        conn.execute("ALTER TABLE matches ADD COLUMN server_id TEXT NOT NULL DEFAULT ''")
    if "accept_deadline" not in match_cols:
        conn.execute("ALTER TABLE matches ADD COLUMN accept_deadline INTEGER NOT NULL DEFAULT 0")
    for col, decl in {
        "provider_server_id": "TEXT NOT NULL DEFAULT ''",
        "provider_match_id": "TEXT NOT NULL DEFAULT ''",
        "provision_state": "TEXT NOT NULL DEFAULT ''",
        "provision_error": "TEXT NOT NULL DEFAULT ''",
        "provision_updated_at": "INTEGER NOT NULL DEFAULT 0",
        "cancel_reason": "TEXT NOT NULL DEFAULT ''",
        "veto_deadline": "INTEGER NOT NULL DEFAULT 0",
        "active_deadline": "INTEGER NOT NULL DEFAULT 0",
        "location": "TEXT NOT NULL DEFAULT ''",
        "t_start_team": "TEXT NOT NULL DEFAULT ''",
    }.items():
        if col not in match_cols:
            conn.execute(f"ALTER TABLE matches ADD COLUMN {col} {decl}")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS user_pings (
            steamid64 TEXT NOT NULL,
            region TEXT NOT NULL,
            location TEXT NOT NULL,
            ping_ms INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (steamid64, region, location)
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_user_pings_region ON user_pings(region, location)")
    mp_cols = {r["name"] for r in conn.execute("PRAGMA table_info(match_players)")}
    if "accepted" not in mp_cols:
        conn.execute("ALTER TABLE match_players ADD COLUMN accepted INTEGER NOT NULL DEFAULT 0")
    for col in ("kast_known", "rating_known"):
        if col not in mp_cols:
            conn.execute(f"ALTER TABLE match_players ADD COLUMN {col} INTEGER NOT NULL DEFAULT 1")
    # Pre-match ELO registration: each player's queue type (solo/duo), duo pair,
    # and locked win/loss deltas so finalization applies the right rule and amounts.
    for col, decl in {
        "queue_mode": "TEXT NOT NULL DEFAULT ''",
        "pair_key": "TEXT NOT NULL DEFAULT ''",
        "elo_win": "INTEGER NOT NULL DEFAULT 0",
        "elo_loss": "INTEGER NOT NULL DEFAULT 0",
    }.items():
        if col not in mp_cols:
            conn.execute(f"ALTER TABLE match_players ADD COLUMN {col} {decl}")
    elo_cols = {r["name"] for r in conn.execute("PRAGMA table_info(elo_history)")}
    for col, decl in {"mode": "TEXT NOT NULL DEFAULT 'solo'", "pair_key": "TEXT NOT NULL DEFAULT ''"}.items():
        if col not in elo_cols:
            conn.execute(f"ALTER TABLE elo_history ADD COLUMN {col} {decl}")
    ev_cols = {r["name"] for r in conn.execute("PRAGMA table_info(stripe_events)")}
    for col, decl in {"product": "TEXT NOT NULL DEFAULT ''", "steamid64": "TEXT NOT NULL DEFAULT ''"}.items():
        if col not in ev_cols:
            conn.execute(f"ALTER TABLE stripe_events ADD COLUMN {col} {decl}")
    uc_cols = {r["name"] for r in conn.execute("PRAGMA table_info(user_cosmetics)")}
    if "source_ref" not in uc_cols:
        conn.execute("ALTER TABLE user_cosmetics ADD COLUMN source_ref TEXT NOT NULL DEFAULT ''")
    srv_cols = {r["name"] for r in conn.execute("PRAGMA table_info(servers)")}
    if "max_matches" not in srv_cols:
        conn.execute("ALTER TABLE servers ADD COLUMN max_matches INTEGER NOT NULL DEFAULT 1")
    if "rcon_addr" not in srv_cols:
        conn.execute("ALTER TABLE servers ADD COLUMN rcon_addr TEXT NOT NULL DEFAULT ''")
    vs_cols = {r["name"] for r in conn.execute("PRAGMA table_info(voice_signals)")}
    for col in ("from_session", "to_session"):
        if col not in vs_cols:
            conn.execute(f"ALTER TABLE voice_signals ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
    msg_cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
    if "read_at" not in msg_cols:
        conn.execute("ALTER TABLE messages ADD COLUMN read_at INTEGER NOT NULL DEFAULT 0")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_unread ON messages(to_sid, read_at)")
    ticket_cols = {r["name"] for r in conn.execute("PRAGMA table_info(tickets)")}
    if "priority" not in ticket_cols:
        conn.execute("ALTER TABLE tickets ADD COLUMN priority TEXT NOT NULL DEFAULT 'normal'")
    if "updated_at" not in ticket_cols:
        conn.execute("ALTER TABLE tickets ADD COLUMN updated_at INTEGER NOT NULL DEFAULT 0")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS ticket_replies (
               id TEXT PRIMARY KEY,
               ticket_id TEXT NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
               steamid64 TEXT NOT NULL,
               body TEXT NOT NULL,
               is_staff INTEGER NOT NULL DEFAULT 0,
               is_internal INTEGER NOT NULL DEFAULT 0,
               created_at INTEGER NOT NULL
           )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ticket_replies_ticket ON ticket_replies(ticket_id, created_at)")
    conn.execute("UPDATE tickets SET updated_at=created_at WHERE updated_at=0")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_discord ON users(discord_id) WHERE discord_id IS NOT NULL AND discord_id != ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_matches_pair ON matches(pair_key)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_matches_provider_match ON matches(provider_match_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_matches_provider_server ON matches(provider_server_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_match_veto_match ON match_veto(match_id, id)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_match_veto_unique ON match_veto(match_id, map)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_voice_signals_to ON voice_signals(to_sid, id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_servers_region ON servers(region, status)")
    # The removed client sign-in handshake left this table behind on older DBs.
    conn.execute("DROP TABLE IF EXISTS client_logins")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_elo_history_mode ON elo_history(steamid64, mode, recorded_at)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_qid ON users(qid) WHERE qid IS NOT NULL")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_invite_code ON users(invite_code) WHERE invite_code IS NOT NULL AND invite_code != ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions(steamid64)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_subscriptions_customer ON subscriptions(stripe_customer_id)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS subscription_invoices (
               invoice_id TEXT PRIMARY KEY,
               subscription_id TEXT NOT NULL,
               steamid64 TEXT NOT NULL,
               created_at INTEGER NOT NULL
           )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_subscription_invoices_sub ON subscription_invoices(subscription_id)")
    # Backfill real signed-in users with sequential QIDs and private invite codes.
    for r in conn.execute("SELECT steamid64, qid, invite_code FROM users ORDER BY created_at, rowid").fetchall():
        if r["qid"] is None:
            nxt = conn.execute("SELECT COALESCE(MAX(qid), 0) + 1 FROM users").fetchone()[0]
            conn.execute("UPDATE users SET qid=? WHERE steamid64=?", (nxt, r["steamid64"]))
        if not r["invite_code"]:
            import secrets
            code = secrets.token_hex(4).upper()
            while conn.execute("SELECT 1 FROM users WHERE invite_code=?", (code,)).fetchone():
                code = secrets.token_hex(4).upper()
            conn.execute("UPDATE users SET invite_code=? WHERE steamid64=?", (code, r["steamid64"]))
    conn.commit()


def grant_free_backgrounds(conn, steamid64: str | None = None) -> int:
    """Give every free background to a new account, or backfill all accounts.

    Nebula Drift is the only paid background and is never granted here; it must
    be purchased. Free catalog items are already usable without a row, so this
    explicit inventory grant is safe to run more than once.
    """
    stamp = now()
    if steamid64:
        cur = conn.execute(
            """INSERT OR IGNORE INTO user_cosmetics
               (steamid64, cosmetic_id, acquired_at, source, source_ref)
               SELECT ?, id, ?, 'signup', 'account created'
               FROM cosmetics
               WHERE active=1 AND kind='background' AND tier='free' AND id!='bg-nebula'""",
            (steamid64, stamp),
        )
    else:
        cur = conn.execute(
            """INSERT OR IGNORE INTO user_cosmetics
               (steamid64, cosmetic_id, acquired_at, source, source_ref)
               SELECT u.steamid64, c.id, ?, 'signup', 'account backfill'
               FROM users u CROSS JOIN cosmetics c
               WHERE c.active=1 AND c.kind='background' AND c.tier='free' AND c.id!='bg-nebula'""",
            (stamp,),
        )
    return cur.rowcount


def init_db() -> None:
    # owner/ may be a read-only mount (Docker Compose). Create only when missing.
    if not DATA.exists():
        DATA.mkdir(parents=True, exist_ok=True)
    if not OWNER.exists():
        OWNER.mkdir(parents=True, exist_ok=True)
    (DATA / "attachments").mkdir(parents=True, exist_ok=True)
    (DATA / "backgrounds").mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)
        migrate(conn)
        for row in DEFAULT_COSMETICS:
            conn.execute(
                """INSERT OR IGNORE INTO cosmetics
                   (id, name, kind, tier, price_cents, description, css_value, sort_order)
                   VALUES (?,?,?,?,?,?,?,?)""",
                row,
            )
        conn.execute("UPDATE cosmetics SET name='Holo Edge', description='Thin shifting holographic outline' WHERE id='frame-corner' AND name='Corner Brackets'")
        conn.execute("UPDATE cosmetics SET name='Lone Wolf', description='Complete 25 platform matches' WHERE id='badge-veteran'")
        for frame_id, frame_desc in [(r[0], r[5]) for r in DEFAULT_COSMETICS if r[2] == "frame"]:
            conn.execute(
                "UPDATE cosmetics SET description=? WHERE id=? AND kind='frame'",
                (frame_desc, frame_id),
            )
        # Final badge catalog: No Badge and the old 10-match Lone Wolf are retired; Founder is free.
        conn.execute("UPDATE cosmetics SET tier='free', price_cents=0 WHERE id='badge-founder'")
        conn.execute(
            """DELETE FROM cosmetics WHERE id IN ('badge-none','badge-solo')
               AND id NOT IN (SELECT cosmetic_id FROM user_cosmetics)"""
        )
        conn.execute("UPDATE cosmetics SET active=0 WHERE id IN ('badge-none','badge-solo')")
        conn.execute(
            """UPDATE users SET badge='badge-first'
               WHERE badge IS NULL OR trim(badge)='' OR badge IN ('badge-none','badge-solo')"""
        )
        for cid, cents in {
            "bg-nebula": 99, "frame-aurora": 299, "badge-elo-eater": 199,
            "frame-lumen-blue": 199, "frame-lumen-ice": 199, "frame-lumen-gold": 299,
            "frame-lumen-steel": 99, "frame-lumen-red": 199, "frame-lumen-purple": 199,
            "frame-lumen-green": 99, "frame-lumen-amber": 99, "frame-mono": 299,
            "frame-void-glow": 99, "frame-void": 99, "frame-white": 99,
        }.items():
            conn.execute("UPDATE cosmetics SET price_cents=? WHERE id=?", (cents, cid))
        # Background catalog rule: every background is free and granted to
        # players when their account is created, except Nebula Drift.
        conn.execute(
            """UPDATE cosmetics SET tier='free', price_cents=0
               WHERE kind='background' AND id!='bg-nebula'"""
        )
        conn.execute(
            "UPDATE cosmetics SET tier='paid', price_cents=99 WHERE id='bg-nebula'"
        )
        # Retired Neon Horizon placeholder (never sold): replace with Gold Pulse.
        conn.execute(
            """DELETE FROM cosmetics WHERE id='bg-neon'
               AND NOT EXISTS (SELECT 1 FROM user_cosmetics WHERE cosmetic_id='bg-neon')"""
        )
        conn.execute("UPDATE cosmetics SET active=0 WHERE id='bg-neon'")
        conn.execute("UPDATE users SET background='bg-gold-pulse' WHERE background='bg-neon'")
        grant_free_backgrounds(conn)
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now(),))
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('announcement', '')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('server_addr', '')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('matchmaking_open', '0')")
        conn.commit()


@contextmanager
def connect():
    conn = sqlite3.connect(str(DB_FILE), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
    finally:
        conn.close()


def rowdict(row) -> dict:
    return dict(row) if row is not None else {}


def now() -> int:
    return int(time.time())
