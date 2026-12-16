@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"

:menu
echo.
echo   MarketHub India
echo   ================================================
echo   1   Start live website with Search1API
echo   2   Set up or start Redis        ^(optional^)
echo   3   Set up email sender          ^(optional^)
echo   4   Start demo with sample products
echo   5   Start Prometheus and Grafana
echo   6   Start Elasticsearch, Logstash and Kibana
echo   7   Start live website with both monitoring stacks
echo   8   Stop monitoring services
echo   Q   Quit
echo.
echo   Daily use: choose 1. Enter the API key if prompted.
echo   For all features the first time, use 2, then 3, then 1.
echo   Redis and monitoring need Docker Desktop. Email needs an SMTP login.
echo.
choice /C 12345678Q /N /M "Choose 1 to 8 or Q: "
if errorlevel 9 exit /b 0
if errorlevel 8 goto stopops
if errorlevel 7 goto allops
if errorlevel 6 goto logs
if errorlevel 5 goto metrics
if errorlevel 4 goto demo
if errorlevel 3 goto email
if errorlevel 2 goto redis
if errorlevel 1 goto live
exit /b 0

:metrics
"%PYTHON%" -m backend.operations metrics
goto menu

:logs
"%PYTHON%" -m backend.operations logs
goto menu

:allops
"%PYTHON%" -m backend.operations all
if errorlevel 1 echo Continuing without any unavailable monitoring services.
goto live

:stopops
"%PYTHON%" -m backend.operations stop
goto menu

:redis
echo Checking Docker Desktop...
docker info >nul 2>&1
if errorlevel 1 (
    echo Start Docker Desktop and wait for its engine, then choose 2 again.
    echo You can also choose 1 and use the MongoDB fallback.
    goto menu
)
docker compose up -d --wait redis
if errorlevel 1 (
    echo Redis startup failed. Check Docker and port 6379.
    goto menu
)
docker compose exec -T redis redis-cli ping
if errorlevel 1 (
    echo Redis did not respond. Check Docker Desktop.
) else (
    echo Redis is ready. Choose 3 for email setup or 1 to start.
)
goto menu

:email
echo Enter the sender credentials privately. This checks login without sending email.
"%PYTHON%" -m backend.mail_setup
if errorlevel 1 echo Email setup did not finish. Check the message above.
goto menu

:live
set "MARKET_MODE=imports"
set "SERVER_ARGS=--search1api"
echo Live mode uses your imports database. Searches and scheduled checks can use credits.
goto start

:demo
set "MARKET_MODE=demo"
set "SERVER_ARGS="
echo Demo mode uses a separate database and sample prices.

:start
if not exist "dist\index.html" (
    echo Frontend missing. Run npm ci and npm run build in the project folder.
    pause
    exit /b 1
)
echo MongoDB starts automatically. The first setup may take a few minutes.
echo After startup, open http://127.0.0.1:8000
echo Keep this window open. Press Ctrl+C to stop the server.
"%PYTHON%" -m backend %SERVER_ARGS%
if errorlevel 1 (
    echo Startup failed. Check the message above and the setup steps in README.md.
    pause
    exit /b 1
)
exit /b 0
