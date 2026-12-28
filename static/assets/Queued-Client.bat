@echo off
setlocal
set "URL=https://www.queuedcs.com"
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not exist "%EDGE%" (
  echo Queued needs Microsoft Edge or Google Chrome.
  pause
  exit /b 1
)
start "" "%EDGE%" --app=%URL% --window-size=1280,800 --disable-extensions --no-first-run --no-default-browser-check
