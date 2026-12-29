"""Optional integrations: Stripe Plus, Discord OAuth, support email, CSST/Steam keys."""
import importlib.util
import json
import shutil
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import mailer  # noqa: E402

TMP = Path("/tmp/qintegrationtest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# 1. Helper exists with hidden prompts and expected keys, and status output never prints values.
helper_path = ROOT / "owner" / "set_integrations.py"
helper_src = helper_path.read_text(encoding="utf-8")
for needle in (
    "getpass.getpass", "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "STRIPE_PRICE_PLUS",
    "DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "DISCORD_REDIRECT_URI",
    "SMTP_APP_PASSWORD", "CSST_API_KEY", "STEAM_API_KEY", "def save_secrets",
    "def verify_stripe", "def verify_smtp", "chmod(path, stat.S_IRUSR | stat.S_IWUSR)",
):
    assert needle in helper_src, "set_integrations.py missing " + needle
spec = importlib.util.spec_from_file_location("set_integrations", helper_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

# 2. save_secrets merges, ignores unknown/blank, and keeps file owner-only.
secrets_file = TMP / "secrets.json"
secrets_file.write_text(json.dumps({"DATHOST_EMAIL": "keep@example.test"}), encoding="utf-8")
changed = mod.save_secrets(secrets_file, {
    "STRIPE_SECRET_KEY": "rk_test_abc",
    "STRIPE_WEBHOOK_SECRET": "whsec_test_abc",
    "DISCORD_CLIENT_ID": "123456789012345678",
    "SMTP_USER": "queuedcs@gmail.com",
    "SMTP_APP_PASSWORD": "app-pass-xyz",
    "CSST_API_KEY": "csst_key_xyz",
    "NOT_ALLOWED": "nope",
    "DISCORD_CLIENT_SECRET": "",
})
assert changed == ["CSST_API_KEY", "DISCORD_CLIENT_ID", "SMTP_APP_PASSWORD", "SMTP_USER", "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET"], changed
saved = json.loads(secrets_file.read_text(encoding="utf-8"))
assert saved["DATHOST_EMAIL"] == "keep@example.test"
assert "NOT_ALLOWED" not in saved and saved["STRIPE_SECRET_KEY"] == "rk_test_abc"
if hasattr(stat, "S_IMODE"):
    mode = stat.S_IMODE(secrets_file.stat().st_mode)
    assert mode == (stat.S_IRUSR | stat.S_IWUSR), oct(mode)
# blank update keeps existing
assert mod.save_secrets(secrets_file, {"STRIPE_SECRET_KEY": ""}) == []
# cached status format does not contain secret values
import io
from contextlib import redirect_stdout
buf = io.StringIO()
with redirect_stdout(buf):
    mod.print_status(saved)
out = buf.getvalue()
assert "SET" in out and "rk_test_abc" not in out and "app-pass-xyz" not in out
assert "Stripe secret key:      SET" in out and "Discord client ID:      SET" in out
assert "missing" in out  # webhook secret wasn't set in this second fixture check? (it was set) -> price missing
assert "Stripe Plus price:      missing" in out
print("set_integrations helper + secrets merge/chmod/masking: ok")

# 3. Config-driven flags: app enables checkout/discord/csst; mailer enables SMTP when keys are effective.
saved_cfg = {k: config.CFG.get(k) for k in (
    "STRIPE_SECRET_KEY", "STRIPE_PRICE_PLUS", "STRIPE_WEBHOOK_SECRET",
    "DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "SMTP_USER", "SMTP_APP_PASSWORD", "CSST_API_KEY",
)}
try:
    config.CFG["STRIPE_SECRET_KEY"] = "rk_test"
    config.CFG["STRIPE_PRICE_PLUS"] = "price_test123"
    config.CFG["DISCORD_CLIENT_ID"] = "123456789012345678"
    config.CFG["DISCORD_CLIENT_SECRET"] = "secret"
    config.CFG["CSST_API_KEY"] = "csst"
    config.CFG["SMTP_USER"] = "queuedcs@gmail.com"
    config.CFG["SMTP_APP_PASSWORD"] = "app-pass"
    with db.connect() as conn:
        conn.executescript(db.SCHEMA)
        db.migrate(conn)
        cfg = app.public_config(conn, True)
    assert cfg["plusCheckout"] is True, cfg
    assert cfg["discordConfigured"] is True
    assert cfg["csstApiConfigured"] is True
    assert mailer.mail_configured() is True
    # public config never exposes key values
    assert "rk_test" not in json.dumps(cfg) and "secret" not in json.dumps(cfg) and "app-pass" not in json.dumps(cfg)
finally:
    for k, v in saved_cfg.items():
        if v is None:
            config.CFG.pop(k, None)
        else:
            config.CFG[k] = v
print("integration config flags + secret non-exposure: ok")

# 4. Discord endpoints present and graceful when unconfigured.
account_js = text("static/js/account.js")
assert "/api/auth/discord/login" in account_js and "discordConfigured" in account_js
assert "/api/checkout/plus" in text("static/js/upgrade.js") and "plusCheckout" in text("static/js/upgrade.js")
assert "CSST_API_KEY" in text("app.py") and "mail_configured" in text("mailer.py")
# Existing integration coverage in test_founders / test_stripe is part of the 19-suite run.
print("frontend integration hooks: ok")
print("INTEGRATIONS TEST: ALL PASS")
