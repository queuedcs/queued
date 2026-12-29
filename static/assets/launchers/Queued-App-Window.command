#!/bin/bash
# Queued browser app window launcher for macOS.
URL="https://www.queuedcs.com"
for app in \
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  "$HOME/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge" \
  "$HOME/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"; do
  if [ -x "$app" ]; then
    open -na "$app" --args --app="$URL" --window-size=1280,860 --no-first-run --no-default-browser-check
    exit 0
  fi
done
if [ -x "/Applications/Firefox.app/Contents/MacOS/firefox" ]; then
  open -na "/Applications/Firefox.app" --args -new-window "$URL"
  exit 0
fi
open "$URL"
