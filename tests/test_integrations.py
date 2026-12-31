"""Optional integrations: Stripe Plus, Discord OAuth, support email, CSST/Steam keys."""
import importlib.util
import json
import os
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
    config.CFG["STRIPE_WEBHOOK_SECRET"] = "whsec_test"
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
    # Payment Links are hidden from shop/Plus until a webhook signing secret exists.
    config.CFG["STRIPE_WEBHOOK_SECRET"] = ""
    config.CFG["STRIPE_PAYMENT_LINK_PLUS"] = "https://buy.stripe.com/test_plus"
    with db.connect() as conn:
        cfg_off = app.public_config(conn, True)
    assert cfg_off["plusCheckout"] is False and cfg_off["plusPaymentLink"] == "", cfg_off
    config.CFG["STRIPE_WEBHOOK_SECRET"] = "whsec_test"
    with db.connect() as conn:
        cfg_on = app.public_config(conn, True)
    assert cfg_on["plusCheckout"] is True and cfg_on["plusPaymentLink"] == "https://buy.stripe.com/test_plus", cfg_on
finally:
    for k, v in saved_cfg.items():
        if v is None:
            config.CFG.pop(k, None)
        else:
            config.CFG[k] = v
    config.CFG.pop("STRIPE_PAYMENT_LINK_PLUS", None)
print("integration config flags + secret non-exposure + payment-link webhook gating: ok")

# 3b. Shop link catalog: all paid cosmetics mapped to the owner's Stripe Payment Links by price tier.
shop_links = json.loads((ROOT / "owner" / "cosmetic_links.json").read_text(encoding="utf-8"))
assert len(shop_links) == 15, shop_links
expected_links = {
    "bg-nebula": "https://buy.stripe.com/6oU00kbWS7jofM2ch0eAg05",
    "badge-elo-eater": "https://buy.stripe.com/8x2fZi6Cy47cfM22GqeAg02",
    "frame-lumen-steel": "https://buy.stripe.com/aFaeVe7GC0V07fwdl4eAg04",
    "frame-lumen-green": "https://buy.stripe.com/aFaeVe7GC0V07fwdl4eAg04",
    "frame-lumen-amber": "https://buy.stripe.com/aFaeVe7GC0V07fwdl4eAg04",
    "frame-void-glow": "https://buy.stripe.com/aFaeVe7GC0V07fwdl4eAg04",
    "frame-void": "https://buy.stripe.com/aFaeVe7GC0V07fwdl4eAg04",
    "frame-white": "https://buy.stripe.com/aFaeVe7GC0V07fwdl4eAg04",
    "frame-lumen-blue": "https://buy.stripe.com/14A5kE7GCgTY57o80KeAg03",
    "frame-lumen-ice": "https://buy.stripe.com/14A5kE7GCgTY57o80KeAg03",
    "frame-lumen-red": "https://buy.stripe.com/14A5kE7GCgTY57o80KeAg03",
    "frame-lumen-purple": "https://buy.stripe.com/14A5kE7GCgTY57o80KeAg03",
    "frame-lumen-gold": "https://buy.stripe.com/14AcN68KG5bg2Zg6WGeAg01",
    "frame-mono": "https://buy.stripe.com/14AcN68KG5bg2Zg6WGeAg01",
    "frame-aurora": "https://buy.stripe.com/14AcN68KG5bg2Zg6WGeAg01",
}
assert shop_links == expected_links
shop_prices = json.loads((ROOT / "owner" / "cosmetic_prices.json").read_text(encoding="utf-8"))
assert shop_prices.get("bg-nebula", "").startswith("price_")
for free_bg in ("bg-pulse", "bg-gold-pulse"):
    assert free_bg not in shop_links and free_bg not in shop_prices, "free background still has purchase config: " + free_bg
for needle in ("client_reference_id", "cosmetic_", "plus_", "Q.stripeRefUrl"):
    assert needle in text("static/js/shop.js") or needle in text("static/js/upgrade.js") or needle in text("static/js/home.js") or needle in text("static/js/api.js"), needle
print("Stripe Payment Link mapping + client_reference_id hooks: ok")

# 3c. SMTP connects over IPv4 when available while preserving the real host for STARTTLS.
import socket
class _FakeSMTP:
    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout, self._host = host, port, timeout, host
orig_gai = mailer.socket.getaddrinfo
orig_smtp = mailer.smtplib.SMTP
holder = {}
def fake_gai(host, port, family=0, type=0, proto=0, flags=0):
    holder["family"] = family
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("74.125.141.108", port))]
try:
    mailer.socket.getaddrinfo = fake_gai
    mailer.smtplib.SMTP = lambda host, port, timeout=None: _FakeSMTP(host, port, timeout)
    conn = mailer.smtp_connect("smtp.gmail.com", 587, timeout=5)
    assert holder["family"] == socket.AF_INET
    assert conn.host == "74.125.141.108" and conn.port == 587 and conn.timeout == 5
    assert conn._host == "smtp.gmail.com"
finally:
    mailer.socket.getaddrinfo = orig_gai
    mailer.smtplib.SMTP = orig_smtp
print("SMTP IPv4 connection preference: ok")

# 4. Discord endpoints present and graceful when unconfigured.
account_js = text("static/js/account.js")
assert "/api/auth/discord/login" in account_js and "discordConfigured" in account_js
assert "/api/checkout/plus" in text("static/js/upgrade.js") and "plusCheckout" in text("static/js/upgrade.js")
assert "CSST_API_KEY" in text("app.py") and "mail_configured" in text("mailer.py")
# Existing integration coverage in test_founders / test_stripe is part of the full suite run.
print("frontend integration hooks: ok")

# 5. Encrypted secrets vault: ciphertext at rest, mode 600, service credential dir wins, owner tools decrypt on demand.
import secretstore
assert mod.DEFAULT_SECRETS.name == "secrets.cred" and mod.DEFAULT_SECRETS.suffix == ".cred"
assert "LoadCredentialEncrypted=queued-secrets:" in text("systemd/queued.service")
if shutil.which("systemd-creds"):
    vault = TMP / "vault" / "secrets.cred"
    changed_v = mod.save_secrets(vault, {"STRIPE_SECRET_KEY": "rk_test_vault_only", "STRIPE_PRICE_PLUS": "price_vault"})
    assert changed_v == ["STRIPE_PRICE_PLUS", "STRIPE_SECRET_KEY"], changed_v
    raw = vault.read_bytes()
    assert b"rk_test_vault_only" not in raw and b"price_vault" not in raw and b"STRIPE_SECRET_KEY" not in raw
    assert raw.lstrip()[:1] not in (b"{", b"[")
    assert stat.S_IMODE(vault.stat().st_mode) == 0o600
    assert secretstore.load(vault)["STRIPE_SECRET_KEY"] == "rk_test_vault_only"
    assert mod.load_secrets(vault)["STRIPE_PRICE_PLUS"] == "price_vault"
    assert mod.save_secrets(vault, {"STRIPE_SECRET_KEY": ""}) == []
    # A vault that exists but cannot be decrypted must raise, never silently return {}.
    broken = TMP / "vault" / "broken.cred"
    broken.write_bytes(b"not a systemd credential")
    try:
        secretstore.load(broken)
        raise AssertionError("broken vault did not raise")
    except RuntimeError:
        pass
    saved_cred = os.environ.get("CREDENTIALS_DIRECTORY")
    saved_secrets_file, saved_env_file = config.SECRETS_FILE, config.ENV_FILE
    try:
        cred_root = TMP / "cred"
        cred_root.mkdir(parents=True, exist_ok=True)
        (cred_root / "queued-secrets").write_text(json.dumps({"STRIPE_SECRET_KEY": "rk_from_credential_dir"}), encoding="utf-8")
        os.environ["CREDENTIALS_DIRECTORY"] = str(cred_root)
        config.SECRETS_FILE = TMP / "no-such" / "secrets.json"
        config.ENV_FILE = TMP / "empty.env"
        cfg_cred = config.load_env()
        assert cfg_cred["STRIPE_SECRET_KEY"] == "rk_from_credential_dir"
        # Outside systemd (no CREDENTIALS_DIRECTORY): owner tooling decrypts the vault directly.
        os.environ.pop("CREDENTIALS_DIRECTORY", None)
        config.SECRETS_FILE = vault.with_suffix(".json")  # no plaintext file exists next to the vault
        cfg_vault = config.load_env()
        assert cfg_vault["STRIPE_SECRET_KEY"] == "rk_test_vault_only"
        assert cfg_vault["STRIPE_PRICE_PLUS"] == "price_vault"
    finally:
        config.SECRETS_FILE, config.ENV_FILE = saved_secrets_file, saved_env_file
        if saved_cred is None:
            os.environ.pop("CREDENTIALS_DIRECTORY", None)
        else:
            os.environ["CREDENTIALS_DIRECTORY"] = saved_cred
    print("encrypted secrets vault: ok")
else:
    print("encrypted secrets vault: skipped (systemd-creds not installed)")

print("INTEGRATIONS TEST: ALL PASS")
