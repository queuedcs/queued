# Queued desktop client (Electron)

This is the real client shell: one window, no tabs, no address bar, no tray, no
auto-start and no background process. It loads the live site, so the web app stays
the single source of truth. Closing the window quits it.

## There is no "EXE website"
Electron and Tauri are frameworks, not hosted builders. The free way to produce a
Windows installer is **GitHub Actions** on a Windows runner (free for public repos,
2000 minutes/month for private repos).

## Build it (free)
1. Create a GitHub account and a repository.
2. Push this project to it.
3. Open **Actions → Build Queued client → Run workflow**.
4. Download the `queued-client-windows` artifact when it finishes; it contains
   `Queued Setup ...exe` and a portable exe.
5. Upload that exe to the site or share it directly.

The workflow lives at `.github/workflows/build-client.yml`.

## Local build (if Node is installed)
```bash
cd desktop/electron
npm install
npm start        # run
npm run dist     # build Windows installer + portable exe
```

## Windows warning and code signing
SmartScreen warns about any new unsigned exe. It is not a virus detection.

- Free steps: publish the SHA-256 (the site does), submit the file at
  https://www.microsoft.com/en-us/wdsi/filesubmission, and tell users to click
  "More info" then "Run anyway" only if they downloaded it from queuedcs.com.
- Real fix: get a Windows code-signing certificate, then add `CSC_LINK`
  (base64 PFX) and `CSC_KEY_PASSWORD` as GitHub Actions secrets. The build
  workflow already passes them to electron-builder. Never disable Defender.
- Certificate options, cheapest first: Microsoft Trusted Signing (subscription,
  identity-verified), SignPath Foundation (free for open-source projects), an OV
  certificate, or an EV certificate for the strongest SmartScreen reputation.
  Self-signed certificates do not help; Windows still warns.
- The Advanced Installer signing guide is a useful explanation of the concept
  (https://www.advancedinstaller.com/sign-exe-with-code-signing-certificate.html),
  but we don't need Advanced Installer: electron-builder produces our NSIS
  installer and signs it when `CSC_LINK` is present.

## Notes
- Tauri is an alternative with a much smaller binary, but it needs Rust plus
  Windows cross-build tools. Electron is the fastest reliable path today.
- The client does not auto-update and does not run at login. That is intentional.
