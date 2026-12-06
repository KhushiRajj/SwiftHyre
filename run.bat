@echo off
setlocal

set "ROOT=%~dp0"
pushd "%ROOT%" || goto :error

if not exist "backend\.venv\Scripts\python.exe" (
    where py >nul 2>&1
    if errorlevel 1 (
        echo Python 3.11 is required. Install Python and the Python launcher first.
        goto :error
    )
    py -3.11 --version >nul 2>&1
    if errorlevel 1 (
        echo Python 3.11 is required.
        goto :error
    )
    echo Creating backend virtual environment...
    py -3.11 -m venv "backend\.venv"
    if errorlevel 1 goto :error
)

where node >nul 2>&1
if errorlevel 1 (
    echo Node.js is required. Install Node.js 18 or newer first.
    goto :error
)

where npm >nul 1>&1
if errorlevel 1 (
    echo npm is required. Install Node.js with npm first.
    goto :error
)

"backend\.venv\Scripts\python.exe" -c "import flask, pypdf, swifthire" >nul 2>&1
if errorlevel 1 (
    echo Installing backend dependencies...
    pushd "backend"
    .venv\Scripts\python.exe -m pip install -e .
    if errorlevel 1 (
        popd
        goto :error
    )
    popd
)

if not exist "frontend\node_modules\vite\bin\vite.js" (
    echo Installing frontend dependencies...
    pushd "frontend"
    call npm install
    if errorlevel 1 (
        popd
        goto :error
    )
    popd
)

if exist ".env" (
    for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
        if not "%%~A"=="" set "%%~A=%%~B"
    )
)

if not defined SECRET_KEY set "SECRET_KEY=dev-secret-key"
if not defined FRONTEND_BASE_URL set "FRONTEND_BASE_URL=http://localhost:5173"
if not defined EMAIL_TEST_MODE if not defined SMTP_HOST set "EMAIL_TEST_MODE=true"
if not defined EMAIL_TEST_MODE set "EMAIL_TEST_MODE=false"

if defined DATABASE_URL (
    "backend\.venv\Scripts\python.exe" -c "import os, socket, urllib.parse, psycopg; u=urllib.parse.urlparse(os.environ['DATABASE_URL']); s=socket.create_connection((u.hostname or 'localhost', u.port or 5432), timeout=1.5); s.close()" >nul 2>&1
    if errorlevel 1 (
        echo [SwiftHyre] PostgreSQL is unavailable or psycopg is not installed; falling back to local SQLite.
        set "DATABASE_URL="
    )
)

start "SwiftHyre Backend" /D "%ROOT%backend" cmd /k "call .venv\Scripts\activate.bat && flask --app swifthire:create_app run --debug"
start "SwiftHyre Screening Worker" /D "%ROOT%backend" cmd /k "call .venv\Scripts\activate.bat && .venv\Scripts\python.exe -m swifthire.screening.worker"
start "SwiftHyre Frontend" /D "%ROOT%frontend" cmd /k "call npm run dev -- --host localhost"

echo SwiftHyre is starting.
echo Frontend: http://localhost:5173
echo Backend:  http://127.0.0.1:5000/api/health
echo Screening worker: asynchronous CV screening is enabled.
if /I "%EMAIL_TEST_MODE%"=="true" (
    echo Email test mode is on; messages will appear in the local Email test inbox.
) else if defined SMTP_HOST (
    echo Real email delivery is enabled via SMTP ^(%SMTP_HOST%^).
    if not defined SMTP_USERNAME echo [Warning] SMTP_USERNAME is empty in .env; Gmail sending will fail until set.
    if not defined SMTP_PASSWORD echo [Warning] SMTP_PASSWORD is empty in .env; set a Gmail App Password in .env.
) else (
    if not defined BREVO_API_KEY echo Brevo API key is missing; email sending will fail.
    if not defined BREVO_FROM_EMAIL echo BREVO_FROM_EMAIL is missing; configure a verified Brevo sender.
)
if /I "%PLAYLOGIX_MODE%"=="live" (
    echo PlayLogix live mode is enabled ^(%PLAYLOGIX_BASE_URL%^).
    if not defined PLAYLOGIX_API_KEY echo [Warning] PLAYLOGIX_API_KEY is missing.
)
if not defined ONLINECOMPILER_API_KEY echo OnlineCompiler API key is missing; legacy in-platform coding submissions will be unavailable.
if not defined GROQ_API_KEY echo GROQ_API_KEY is missing; AI screening and interview assistance will be unavailable.
if not defined GEMINI_API_KEY echo GEMINI_API_KEY is missing; live voice interviews will be unavailable.
popd
exit /b 0

:error
popd
echo Startup failed. Review the message above.
pause
exit /b 1
