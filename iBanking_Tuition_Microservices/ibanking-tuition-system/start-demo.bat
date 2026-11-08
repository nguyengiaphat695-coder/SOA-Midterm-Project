@echo off
setlocal
cd /d "%~dp0"
echo === iBanking TDTU Demo ===
docker compose up -d --build --wait --wait-timeout 180
if errorlevel 1 (
  echo Khoi dong that bai. Kiem tra Docker Desktop va xem docker compose logs.
  pause
  exit /b 1
)
for /f "delims=" %%A in ('docker compose port gateway 80') do set "IBK_WEB_BINDING=%%A"
if not defined IBK_WEB_BINDING (
  echo Khong tim thay cong web. Chay docker compose ps de kiem tra.
  pause
  exit /b 1
)
echo WEB: http://%IBK_WEB_BINDING%
echo EMAIL DEMO: http://%IBK_WEB_BINDING%/mail/
start "" "http://%IBK_WEB_BINDING%"
start "" "http://%IBK_WEB_BINDING%/mail/"
pause
