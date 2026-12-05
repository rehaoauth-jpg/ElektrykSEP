#!/usr/bin/env bash
# ==============================================================================
# Elektryk SEP G1 (2026) - Bezpieczny skrypt aktualizacji z GitHuba (Proxmox LXC)
# Przeznaczony do wywołania ręcznego oraz przez timer systemd (co 15 minut).
# ==============================================================================

set -euo pipefail

APP_DIR="${APP_DIR:-/opt/elektryk-sep}"
BRANCH="${BRANCH:-main}"
SERVICE_NAME="${SERVICE_NAME:-elektryk-sep}"
APP_USER="${APP_USER:-elektryk}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8080/api/health}"
MAX_BACKUPS="${MAX_BACKUPS:-5}"

if [ "$(id -u)" -ne 0 ]; then
    echo "[BŁĄD] Uruchom aktualizację jako root (np. wpisz: sudo update)" >&2
    exit 1
fi

if [ ! -d "${APP_DIR}/.git" ]; then
    echo "[BŁĄD] Nie znaleziono repozytorium Git w katalogu: ${APP_DIR}" >&2
    exit 1
fi

git_cmd() {
    git -c safe.directory="$APP_DIR" -C "$APP_DIR" "$@"
}

echo "[INFO] Sprawdzanie aktualizacji w gałęzi '${BRANCH}' (${APP_DIR})..."
git_cmd fetch origin "$BRANCH" --quiet

LOCAL_REV="$(git_cmd rev-parse HEAD)"
REMOTE_REV="$(git_cmd rev-parse "origin/${BRANCH}")"

if [ "$LOCAL_REV" = "$REMOTE_REV" ]; then
    echo "[OK] Brak nowych zmian (HEAD=${LOCAL_REV:0:7}). Restart usługi nie jest wymagany."
    exit 0
fi

echo "[INFO] Wykryto nową wersję: ${LOCAL_REV:0:7} -> ${REMOTE_REV:0:7}"

# 1. Bezpieczny backup bazy postępów SQLite przed aktualizacją
DB_FILE="${APP_DIR}/data/progress.db"
BACKUP_DIR="${APP_DIR}/data/backups"

if [ -f "$DB_FILE" ]; then
    mkdir -p "$BACKUP_DIR"
    TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
    BACKUP_FILE="${BACKUP_DIR}/progress-${TIMESTAMP}.db"

    if command -v sqlite3 >/dev/null 2>&1; then
        sqlite3 "$DB_FILE" ".backup '${BACKUP_FILE}'"
    else
        cp -p "$DB_FILE" "$BACKUP_FILE"
    fi
    echo "[OK] Utworzono backup bazy danych: ${BACKUP_FILE}"

    # Retencja maksymalnie MAX_BACKUPS (domyślnie 5) najnowszych kopii
    mapfile -t OLD_BACKUPS < <(ls -1t "${BACKUP_DIR}"/progress-*.db 2>/dev/null | tail -n +"$((MAX_BACKUPS + 1))" || true)
    for old_file in "${OLD_BACKUPS[@]}"; do
        if [ -n "$old_file" ] && [ -f "$old_file" ]; then
            rm -f "$old_file"
            echo "[INFO] Usunięto stary backup: ${old_file}"
        fi
    done
fi

# 2. Sprawdzenie czy zmienił się plik requirements.txt
REQ_CHANGED="false"
if git_cmd diff --name-only "$LOCAL_REV" "$REMOTE_REV" -- requirements.txt | grep -q "requirements.txt"; then
    REQ_CHANGED="true"
fi

# 3. Aktualizacja kodu źródłowego (fast-forward only)
echo "[INFO] Pobieranie zmian (git pull --ff-only origin ${BRANCH})..."
git_cmd pull --ff-only origin "$BRANCH"

# 4. Aktualizacja zależności Pythona jeśli trzeba lub brak .venv
if [ ! -x "${APP_DIR}/.venv/bin/pip" ]; then
    echo "[INFO] Odtwarzanie środowiska wirtualnego .venv..."
    python3 -m venv "${APP_DIR}/.venv"
    REQ_CHANGED="true"
fi

if [ "$REQ_CHANGED" = "true" ]; then
    echo "[INFO] Wykryto zmiany w requirements.txt — aktualizacja pakietów..."
    "${APP_DIR}/.venv/bin/pip" install --quiet --no-cache-dir -r "${APP_DIR}/requirements.txt"
else
    echo "[INFO] Brak zmian w requirements.txt — pomijam reinstalację pakietów."
fi

# 5. Uprawnienia plików, skryptów oraz komendy globalnej 'update'
chmod +x "${APP_DIR}/deploy/proxmox-lxc/install.sh" "${APP_DIR}/deploy/proxmox-lxc/update.sh" || true
if id -u "$APP_USER" >/dev/null 2>&1; then
    chown -R "${APP_USER}:${APP_USER}" "$APP_DIR"
fi

if [ ! -x /usr/local/bin/update ] && [ "$(id -u)" -eq 0 ]; then
    cat <<EOF > /usr/local/bin/update
#!/usr/bin/env bash
export APP_DIR="${APP_DIR}"
export BRANCH="${BRANCH}"
export SERVICE_NAME="${SERVICE_NAME}"
export APP_USER="${APP_USER}"
exec "${APP_DIR}/deploy/proxmox-lxc/update.sh" "\$@"
EOF
    chmod 755 /usr/local/bin/update
    ln -sf /usr/local/bin/update /usr/local/bin/elektryk-update
fi

# 6. Restart usługi systemd i kontrola zdrowia
if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files "${SERVICE_NAME}.service" >/dev/null 2>&1; then
    echo "[INFO] Restartowanie usługi ${SERVICE_NAME}..."
    systemctl restart "$SERVICE_NAME"

    HEALTH_OK="false"
    for _ in $(seq 1 15); do
        if curl -sf "$HEALTH_URL" >/dev/null 2>&1; then
            HEALTH_OK="true"
            break
        fi
        sleep 1
    done

    if [ "$HEALTH_OK" = "true" ]; then
        echo "[OK] Aktualizacja zakończona sukcesem! Serwer odpowiada na ${HEALTH_URL}."
    else
        echo "[BŁĄD] Usługa ${SERVICE_NAME} zrestartowana, ale ${HEALTH_URL} nie odpowiada!" >&2
        exit 1
    fi
else
    echo "[INFO] Pominięto restart systemd (usługa ${SERVICE_NAME} nie jest zarejestrowana)."
fi
