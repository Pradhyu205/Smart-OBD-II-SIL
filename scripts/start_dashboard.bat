@echo off
title Automotive Dashboard - Startup
color 0B

echo.
echo ==========================================
echo       AUTOMOTIVE DASHBOARD STARTUP
echo ==========================================
echo.

echo [1/4] Starting InfluxDB...
start "InfluxDB" /min "C:\influxdb2\influxd.exe"

echo.
echo [2/4] Starting Grafana...
"C:\Program Files\GrafanaLabs\svc-13.1.2.0\nssm.exe" start Grafana

echo.
echo [3/4] Starting Grafana Image Renderer...

powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8081 -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"

if errorlevel 1 (
start "Grafana Image Renderer" /min "C:\Grafana-Renderer\grafana-image-renderer-windows-amd64.exe" server --browser.path "C:\Program Files\Google\Chrome\Application\chrome.exe" --server.auth-token "%GRAFANA_RENDER_TOKEN%"
echo Renderer launched.
) else (
echo Renderer is already running.
)

echo.
echo [4/4] Waiting for services to initialize...
timeout /t 10 /nobreak >nul

echo.
echo Opening dashboards...

start "" "http://localhost:3000"
start "" "http://localhost:8086"

echo.
echo ==========================================
echo       STARTUP COMMANDS COMPLETED
echo ==========================================
echo.
pause
