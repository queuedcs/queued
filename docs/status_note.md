
## MAIN FOCUS — Queued (CS2 solo/duo platform, 2026-12-27)

Owner redirected primary focus from ClearDesk to **Queued**. Full Phase 1 built in `~/queued`
(separate user systemd services `queued.service` + `tunnel-queued.service`, both active,
`Restart=always`, zero restarts, ~16 MB + 26 MB RSS). Verified with `python3 tools/check.py`
and `python3 tools/smoke.py`: ALL PASS, zero console errors, zero overflow, real rows only
(0 users / 0 matches / 0 revenue). Steam OpenID sign-in, 1–2 agent staging lobby, full
profiles with platform match stats + `.rip` (csst.at) intel, compare, NA/EU leaderboards,
cosmetics, match reports, support, and signed Stripe webhook gating.

Current quick-tunnel preview URL is tracked in `~/agent-office/public_urls.json` under `queued`.
Owner still needs to supply `STEAM_API_KEY`, `CSST_API_KEY` and Stripe webhook/payment links
locally via `Save Queued Owner Key.bat`, and purchase the domain for a stable Steam OpenID realm.
ClearDesk services remain running and untouched.
