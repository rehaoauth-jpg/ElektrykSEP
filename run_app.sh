#!/usr/bin/env bash
# ========================================================
#   SEP G1 (Elektryka 2026) - Platforma Egzaminacyjna E/D
#   Skrypt uruchomieniowy dla systemów Linux / macOS / WSL
# ========================================================

set -e

cd "$(dirname -- "$0")"

echo "========================================================"
echo "  ⚡ SEP G1 (Elektryka 2026) - Uruchamianie Aplikacji"
echo "========================================================"
echo ""

# 1. Wykrywanie interpretera Python
PYTHON_BIN=""

if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
fi

if [ -z "$PYTHON_BIN" ]; then
    echo "[BŁĄD] Nie znaleziono interpretera Python w systemie!"
    echo "Zainstaluj Python 3.11 lub nowszy: https://www.python.org/"
    exit 1
fi

echo "[OK] Wykryto interpreter: $($PYTHON_BIN --version)"

# 2. Tworzenie środowiska wirtualnego jeśli nie istnieje
if [ ! -d ".venv" ] || [ ! -f ".venv/bin/activate" ]; then
    echo "[INFO] Tworzenie wirtualnego środowiska .venv..."
    $PYTHON_BIN -m venv .venv
    echo "[OK] Utworzono wirtualne środowisko .venv."
fi

# 3. Aktywacja środowiska wirtualnego
echo "[INFO] Aktywacja środowiska wirtualnego..."
source .venv/bin/activate

# 4. Instalacja zależności
echo "[INFO] Weryfikacja i instalacja pakietów z requirements.txt..."
python -m pip install --quiet --upgrade "pip>=26.2" "setuptools>=84.1.0"
python -m pip install --quiet --require-hashes -r requirements.txt
echo "[OK] Zależności zainstalowane pomyślnie."
echo ""

# 5. Start aplikacji
echo "========================================================"
echo "  ✅ Aplikacja gotowa!"
echo "  🌐 Otwórz w przeglądarce: http://localhost:8080"
echo "========================================================"
echo ""
echo "Uruchamianie serwera Uvicorn (naciśnij Ctrl+C, aby zatrzymać)..."
echo ""

BIND_HOST="${BIND_HOST:-${HOST:-127.0.0.1}}"
exec python -m uvicorn backend.main:app --host "$BIND_HOST" --port "${PORT:-8080}"
