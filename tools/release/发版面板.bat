@echo off
rem ============================================================
rem Standalone release panel launcher (ASCII-only, keep CRLF).
rem Starts tools\release\serve.js (127.0.0.1:8130) which serves
rem the panel page and opens it in the default browser.
rem Independent from the Taguya main backend (8765) - works even
rem when the main app is not running. Requires Node.js 18+.
rem ============================================================
start "Taguya ReleasePanel" /min node "%~dp0serve.js"
