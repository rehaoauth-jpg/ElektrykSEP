@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

title SEP G1 Elektryka 2026 - Uruchamianie Aplikacji
echo ========================================================
echo   SEP G1 (Elektryka 2026) - Platforma Egzaminacyjna E/D
echo ========================================================
echo.

:: 1. Wykrywanie Pythona
set "PY_CMD="

where python >nul 2>&1
if %ERRORLEVEL% equ 0 (
    set "PY_CMD=python"
) else (
    where py >nul 2>&1
    if %ERRORLEVEL% equ 0 (
        set "PY_CMD=py"
    ) else if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
        set "PY_CMD=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    ) else if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
        set "PY_CMD=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    ) else if exist "C:\Python311\python.exe" (
        set "PY_CMD=C:\Python311\python.exe"
    ) else if exist "C:\Python312\python.exe" (
        set "PY_CMD=C:\Python312\python.exe"
    )
)

if "%PY_CMD%"=="" (
    echo [BLAD] Nie znaleziono interpretera Python w systemie!
    echo Zainstaluj Python 3.11+ z oficjalnej strony: https://www.python.org/
    echo Pamietaj o zaznaczeniu opcji 'Add Python to PATH' podczas instalacji.
    pause
    exit /b 1
)

echo [OK] Wykryto interpreter: %PY_CMD%

:: 2. Weryfikacja / tworzenie srodowiska wirtualnego (.venv)
if not exist ".venv\Scripts\activate.bat" (
    echo [INFO] Tworzenie wirtualnego srodowiska .venv...
    "%PY_CMD%" -m venv .venv
    if %ERRORLEVEL% neq 0 (
        echo [BLAD] Nie udalo sie utworzyc wirtualnego srodowiska .venv.
        pause
        exit /b 1
    )
    echo [OK] Utworzono wirtualne srodowisko .venv.
)

:: 3. Aktywacja srodowiska wirtualnego
echo [INFO] Aktywacja srodowiska wirtualnego...
call .venv\Scripts\activate.bat

:: 4. Instalacja zaleznosci
echo [INFO] Weryfikacja i instalacja wymaganych pakietow...
python -m pip install --quiet --upgrade "pip>=26.2" "setuptools>=84.1.0"
python -m pip install --quiet --require-hashes -r requirements.txt
if %ERRORLEVEL% neq 0 (
    echo [BLAD] Wystapil blad podczas instalacji zaleznosci z requirements.txt.
    pause
    exit /b 1
)
echo [OK] Zaleznosci zainstalowane pomyslnie.
echo.

:: 5. Start aplikacji
echo ========================================================
echo   Aplikacja gotowa!
echo   Otworz w przegladarce: http://localhost:8080
echo ========================================================
echo.
echo Uruchamianie serwera Uvicorn (nacisnij Ctrl+C, aby zakonczyc)...
echo.

if not defined BIND_HOST (
    if defined HOST (
        set "BIND_HOST=%HOST%"
    ) else (
        set "BIND_HOST=127.0.0.1"
    )
)
if not defined PORT set "PORT=8080"

python -m uvicorn backend.main:app --host "%BIND_HOST%" --port "%PORT%"
