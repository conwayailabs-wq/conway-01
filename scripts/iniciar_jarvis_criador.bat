@echo off
setlocal
set "REPO_DIR=%~dp0.."
cd /d "%REPO_DIR%"

set "PYTHON_EXE=%REPO_DIR%\venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"
set "OPENJARVIS_EXE=%USERPROFILE%\.openjarvis\venv\Scripts\jarvis.exe"
set "HUD_PROFILE=%REPO_DIR%\data\jarvis_hud_profile"
if not exist "%HUD_PROFILE%" mkdir "%HUD_PROFILE%"

if exist "%OPENJARVIS_EXE%" (
  powershell -NoProfile -Command "try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8798/health' -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } } catch {}; exit 1"
  if not %errorlevel%==0 (
    echo [OpenJarvis Oficial] Iniciando servidor Stanford OpenJarvis em 127.0.0.1:8798...
    start "OpenJarvis Official Server (:8798)" /MIN "%OPENJARVIS_EXE%" serve --host 127.0.0.1 --port 8798
  )
)

powershell -NoProfile -Command "try { $j = Invoke-RestMethod -Uri 'http://127.0.0.1:8799/api/jarvis/health' -TimeoutSec 2; if ($j.version -eq '3.2') { exit 0 } else { exit 2 } } catch { exit 1 }"
set "H_RC=%errorlevel%"
if "%H_RC%"=="0" goto check_sentinel
if "%H_RC%"=="2" (
  echo [Conway Jarvis v3.2] Versao antiga detectada na porta 8799. Reiniciando para v3.2...
  powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and ($_.CommandLine -like '*jarvis_founder_server.py*' -or $_.CommandLine -like '*jarvis_desktop_sentinel.py*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
  timeout /t 1 /nobreak >nul
)

echo [Conway Jarvis v3.2] Iniciando servidor privado v3.2 em 127.0.0.1:8799...
start "Conway Jarvis Server (Criador)" /MIN "%PYTHON_EXE%" "%REPO_DIR%\scripts\jarvis_founder_server.py"
powershell -NoProfile -Command "for ($i=0; $i -lt 18; $i++) { Start-Sleep -Milliseconds 350; try { $j = Invoke-RestMethod -Uri 'http://127.0.0.1:8799/api/jarvis/health' -TimeoutSec 1; if ($j.version -eq '3.2') { break } } catch {} }"

:check_sentinel
powershell -NoProfile -Command "try { $u = Invoke-RestMethod -Uri 'http://127.0.0.1:8799/api/jarvis/ui-state' -TimeoutSec 2; if ($u.sentinel_active) { exit 0 } } catch {}; exit 1"
if %errorlevel%==0 goto open_hud

echo [Conway Jarvis v3.2] Iniciando Sentinela Desktop de 2 Palmas...
start "Conway Jarvis Sentinel (2 Palmas)" /MIN "%PYTHON_EXE%" "%REPO_DIR%\scripts\jarvis_desktop_sentinel.py"

:open_hud
if exist "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" (
  start "" "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --user-data-dir="%HUD_PROFILE%" --app="http://127.0.0.1:8799/" --start-fullscreen --no-first-run --no-default-browser-check
  goto done
)
if exist "C:\Program Files\Google\Chrome\Application\chrome.exe" (
  start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --user-data-dir="%HUD_PROFILE%" --app="http://127.0.0.1:8799/" --start-fullscreen --no-first-run --no-default-browser-check
  goto done
)
start "" "http://127.0.0.1:8799/"

:done
endlocal
