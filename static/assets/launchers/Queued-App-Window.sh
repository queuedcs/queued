#!/bin/sh
# Queued browser app window launcher for Linux.
URL="https://www.queuedcs.com"
for browser in google-chrome google-chrome-stable chromium chromium-browser microsoft-edge microsoft-edge-stable; do
  if command -v "$browser" >/dev/null 2>&1; then
    "$browser" --app="$URL" --window-size=1280,860 --no-first-run --no-default-browser-check >/dev/null 2>&1 &
    exit 0
  fi
done
if command -v firefox >/dev/null 2>&1; then
  firefox -new-window "$URL" >/dev/null 2>&1 &
  exit 0
fi
if command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$URL" >/dev/null 2>&1 &
  exit 0
fi
echo "Install Chrome, Edge, or Firefox to open Queued."
