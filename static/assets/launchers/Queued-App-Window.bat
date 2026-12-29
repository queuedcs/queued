@echo off
setlocal
set "URL=https://www.queuedcs.com"
set "BROWSER="
for %%B in (
  "%ProgramFiles%\Google\Chrome\Application\chrome.exe"
  "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
  "%LocalAppData%\Google\Chrome\Application\chrome.exe"
  "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
  "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
  "%LocalAppData%\Microsoft\Edge\Application\msedge.exe"
) do (
  if not defined BROWSER if exist "%%~B" set "BROWSER=%%~B"
)
if defined BROWSER (
  start "" "%BROWSER%" "--app=%URL%" --window-size=1280,860 --no-first-run --no-default-browser-check
  exit /b 0
)
set "FIREFOX="
for %%B in (
  "%ProgramFiles%\Mozilla Firefox\firefox.exe"
  "%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe"
  "%LocalAppData%\Mozilla Firefox\firefox.exe"
) do (
  if not defined FIREFOX if exist "%%~B" set "FIREFOX=%%~B"
)
if defined FIREFOX (
  start "" "%FIREFOX%" -new-window "%URL%"
  exit /b 0
)
start "" "%URL%"
