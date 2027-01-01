#!/usr/bin/env bash
# ==============================================================================
# Elektryk SEP G1 (2026) - Bezpieczny skrypt aktualizacji z GitHuba (Proxmox LXC)
# Przeznaczony do ręcznego wywołania jako root ('update' / 'elektryk-update').
# Opcjonalny timer systemd jest domyślnie wyłączony ze względów bezpieczeństwa.
# ==============================================================================

set -euo pipefail
umask 022

APP_DIR="${APP_DIR:-/opt/elektryk-sep}"
BRANCH="${BRANCH:-main}"
SERVICE_NAME="${SERVICE_NAME:-elektryk-sep}"
APP_USER="${APP_USER:-elektryk}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8080/api/health}"
MAX_BACKUPS="${MAX_BACKUPS:-5}"

validate_inputs() {
    if [[ ! "$APP_DIR" =~ ^/[a-zA-Z0-9_./-]+$ ]] || [[ "/${APP_DIR}/" == *"/../"* ]] || [[ "/${APP_DIR}/" == *"/./"* ]]; then
        echo "[BŁĄD] Nieprawidłowa ścieżka APP_DIR: '${APP_DIR}'." >&2
        exit 1
    fi
    while [ "$APP_DIR" != "/" ] && [ "${APP_DIR%/}" != "$APP_DIR" ]; do
        APP_DIR="${APP_DIR%/}"
    done
    if [ "$APP_DIR" = "/" ]; then
        echo "[BŁĄD] APP_DIR nie może wskazywać katalogu głównego '/'." >&2
        exit 1
    fi
    if [[ ! "$BRANCH" =~ ^[a-zA-Z0-9_./-]+$ ]] || [[ "$BRANCH" == -* ]]; then
        echo "[BŁĄD] Nieprawidłowa nazwa gałęzi BRANCH: '${BRANCH}'." >&2
        exit 1
    fi
    if [[ ! "$APP_USER" =~ ^[a-z_][a-z0-9_-]*$ ]]; then
        echo "[BŁĄD] Nieprawidłowa nazwa użytkownika APP_USER: '${APP_USER}'." >&2
        exit 1
    fi
    if [[ ! "$SERVICE_NAME" =~ ^[a-zA-Z0-9_.-]+$ ]]; then
        echo "[BŁĄD] Nieprawidłowa nazwa usługi SERVICE_NAME: '${SERVICE_NAME}'." >&2
        exit 1
    fi
    if [[ ! "$MAX_BACKUPS" =~ ^[0-9]+$ ]] || [ "$MAX_BACKUPS" -lt 1 ]; then
        echo "[BŁĄD] Nieprawidłowa wartość MAX_BACKUPS: '${MAX_BACKUPS}'." >&2
        exit 1
    fi
}

verify_root_owned_path() {
    local target="$1"
    local label="${2:-$1}"
    if [ -L "$target" ]; then
        echo "[BŁĄD] Bezpieczeństwo: '${label}' (${target}) jest dowiązaniem symbolicznym. Przerywam!" >&2
        exit 1
    fi
    if [ ! -e "$target" ]; then
        echo "[BŁĄD] Bezpieczeństwo: '${label}' (${target}) nie istnieje. Przerywam!" >&2
        exit 1
    fi
    local uid mode
    uid="$(stat -c '%u' "$target")"
    mode="$(stat -c '%a' "$target")"
    if [ "$uid" -ne 0 ]; then
        echo "[BŁĄD] Bezpieczeństwo: '${label}' (${target}) nie należy do root (UID=${uid}). Przerywam!" >&2
        exit 1
    fi
    if [ "$(( 8#$mode & 8#022 ))" -ne 0 ]; then
        echo "[BŁĄD] Bezpieczeństwo: '${label}' (${target}) jest zapisywalny dla grupy lub innych (mode=${mode}). Przerywam!" >&2
        exit 1
    fi
}

verify_parent_dirs() {
    local path="$1"
    local dir
    dir="$(dirname "$path")"
    while true; do
        verify_root_owned_path "$dir" "katalog nadrzędny"
        if [ "$dir" = "/" ]; then
            break
        fi
        dir="$(dirname "$dir")"
    done
}

verify_subtree_root_owned() {
    local root_path="$1"
    local label="$2"
    local allow_symlinks="${3:-false}"
    local bad_entry=""
    if [ "$allow_symlinks" = "true" ]; then
        bad_entry="$(find "$root_path" \( ! -user 0 -o \( ! -type l -perm /022 \) \) -print -quit)"
    else
        bad_entry="$(find "$root_path" \( -type l -o ! -user 0 -o -perm /022 \) -print -quit)"
    fi
    if [ -n "$bad_entry" ]; then
        echo "[BŁĄD] Bezpieczeństwo: wykryto niezaufaną własność lub uprawnienia w '${label}': ${bad_entry}. Przerywam!" >&2
        exit 1
    fi
}

verify_app_tree_integrity() {
    verify_parent_dirs "$APP_DIR"
    verify_root_owned_path "$APP_DIR" "APP_DIR"
    verify_root_owned_path "${APP_DIR}/.git" "APP_DIR/.git"
    verify_root_owned_path "${APP_DIR}/deploy" "APP_DIR/deploy"
    verify_root_owned_path "${APP_DIR}/deploy/proxmox-lxc" "APP_DIR/deploy/proxmox-lxc"
    verify_root_owned_path "${APP_DIR}/deploy/proxmox-lxc/update.sh" "update.sh"

    if [ ! -d "$APP_DIR" ] || [ ! -d "${APP_DIR}/.git" ] || [ ! -d "${APP_DIR}/deploy/proxmox-lxc" ] || [ ! -f "${APP_DIR}/deploy/proxmox-lxc/update.sh" ]; then
        echo "[BŁĄD] Bezpieczeństwo: nieprawidłowa struktura katalogów w ${APP_DIR}. Przerywam!" >&2
        exit 1
    fi

    verify_subtree_root_owned "${APP_DIR}/.git" "APP_DIR/.git" "false"
    verify_subtree_root_owned "${APP_DIR}/deploy" "APP_DIR/deploy" "false"

    if [ -e "${APP_DIR}/.venv" ]; then
        verify_root_owned_path "${APP_DIR}/.venv" ".venv"
        verify_subtree_root_owned "${APP_DIR}/.venv" ".venv" "true"
    fi
    if [ -e "${APP_DIR}/requirements.txt" ]; then
        verify_root_owned_path "${APP_DIR}/requirements.txt" "requirements.txt"
    fi
    if [ -L "${APP_DIR}/data" ]; then
        echo "[BŁĄD] Bezpieczeństwo: '${APP_DIR}/data' jest dowiązaniem symbolicznym. Przerywam!" >&2
        exit 1
    fi

    # Żaden plik/katalog aplikacji poza ${APP_DIR}/data nie może należeć do innego użytkownika niż root
    local bad_app_entry
    bad_app_entry="$(find "$APP_DIR" -path "${APP_DIR}/data" -prune -o \( ! -user 0 -o \( ! -type l -perm /022 \) \) -print -quit)"
    if [ -n "$bad_app_entry" ]; then
        echo "[BŁĄD] Bezpieczeństwo: element poza 'data/' nie należy do root lub jest zapisywalny dla grupy/innych: ${bad_app_entry}. Przerywam!" >&2
        exit 1
    fi
}

git_cmd() {
    # Bezpieczeństwo: wykonywane dopiero po verify_app_tree_integrity (root:root).
    # safe.directory="$APP_DIR" obsługuje poprawnie wywołanie przez 'sudo update',
    # a core.hooksPath=/dev/null blokuje wykonywanie lokalnych hooków Git.
    git -c safe.directory="$APP_DIR" -c core.hooksPath=/dev/null -C "$APP_DIR" "$@"
}

apply_permissions() {
    # Kod aplikacji, .git, .venv i deploy należą wyłącznie do root:root.
    find "$APP_DIR" -path "${APP_DIR}/data" -prune -o -exec chown -h root:root {} +
    find "$APP_DIR" -path "${APP_DIR}/data" -prune -o ! -type l -exec chmod go-w {} +

    chmod 0755 "$APP_DIR"
    chmod 0755 \
        "${APP_DIR}/deploy/proxmox-lxc/install.sh" \
        "${APP_DIR}/deploy/proxmox-lxc/update.sh" \
        "${APP_DIR}/deploy/proxmox-lxc/ct-elektryk-sep.sh"
    chmod 0644 \
        "${APP_DIR}/deploy/proxmox-lxc/elektryk-sep.service" \
        "${APP_DIR}/deploy/proxmox-lxc/elektryk-sep-update.service" \
        "${APP_DIR}/deploy/proxmox-lxc/elektryk-sep-update.timer"

    if [ -f "${APP_DIR}/.env" ] && [ ! -L "${APP_DIR}/.env" ]; then
        chown root:root "${APP_DIR}/.env"
        chmod 0600 "${APP_DIR}/.env"
    fi

    if [ -L "${APP_DIR}/data" ]; then
        echo "[BŁĄD] Bezpieczeństwo: '${APP_DIR}/data' jest dowiązaniem symbolicznym. Przerywam!" >&2
        exit 1
    fi
    mkdir -p "${APP_DIR}/data/backups"
    if [ -L "${APP_DIR}/data/backups" ]; then
        echo "[BŁĄD] Bezpieczeństwo: '${APP_DIR}/data/backups' jest dowiązaniem symbolicznym. Przerywam!" >&2
        exit 1
    fi
    if [ -n "$(find "${APP_DIR}/data/backups" -type l -print -quit)" ]; then
        echo "[BŁĄD] Bezpieczeństwo: wykryto dowiązanie symboliczne w ${APP_DIR}/data/backups. Przerywam!" >&2
        exit 1
    fi

    # Użytkownik ${APP_USER} ma prawo zapisu WYŁĄCZNIE w ${APP_DIR}/data (bez backups i questions.json).
    if id -u "$APP_USER" >/dev/null 2>&1; then
        chown "${APP_USER}:${APP_USER}" "${APP_DIR}/data"
        chmod 0750 "${APP_DIR}/data"
        find "${APP_DIR}/data" -maxdepth 1 -type f ! -name "questions.json" -exec chown "${APP_USER}:${APP_USER}" {} +
        find "${APP_DIR}/data" -maxdepth 1 -type f ! -name "questions.json" -exec chmod 0640 {} +
        if [ -f "${APP_DIR}/data/.session_secret" ] && [ ! -L "${APP_DIR}/data/.session_secret" ]; then
            chmod 0600 "${APP_DIR}/data/.session_secret"
        fi
    fi

    if [ -f "${APP_DIR}/data/questions.json" ] && [ ! -L "${APP_DIR}/data/questions.json" ]; then
        chown root:root "${APP_DIR}/data/questions.json"
        chmod 0644 "${APP_DIR}/data/questions.json"
    fi

    chown -R root:root "${APP_DIR}/data/backups"
    chmod 0700 "${APP_DIR}/data/backups"
    find "${APP_DIR}/data/backups" -type f -exec chmod 0600 {} +
}

SERVICE_EXISTS="false"
SERVICE_STOPPED="false"
DATA_NEEDS_PERMS="false"
LOCAL_REV=""
PULL_ATTEMPTED="false"
DEPS_TOUCHED="false"
UPDATE_OK="false"

sync_systemd_unit() {
    UNIT_SRC="${APP_DIR}/deploy/proxmox-lxc/elektryk-sep.service"
    UNIT_DST="/etc/systemd/system/${SERVICE_NAME}.service"
    if [ -f "$UNIT_SRC" ] && [ ! -L "$UNIT_SRC" ]; then
        verify_root_owned_path "$UNIT_SRC" "elektryk-sep.service"
        if [ -L "$UNIT_DST" ]; then
            echo "[BŁĄD] Bezpieczeństwo: ${UNIT_DST} jest dowiązaniem symbolicznym. Przerywam!" >&2
            exit 1
        fi
        echo "[INFO] Synchronizacja unitu systemd (${UNIT_DST})..."
        sed -e "s|/opt/elektryk-sep|${APP_DIR}|g" \
            -e "s|^User=elektryk$|User=${APP_USER}|" \
            -e "s|^Group=elektryk$|Group=${APP_USER}|" \
            "$UNIT_SRC" > "$UNIT_DST"
        chown root:root "$UNIT_DST"
        chmod 0644 "$UNIT_DST"
        systemctl daemon-reload
    fi
}

rollback_failed_update() {
    # Wywoływane z cleanup_on_exit po błędzie, gdy git pull już się wykonał.
    # Cofa HEAD do LOCAL_REV, żeby kolejne 'update' ponowiło aktualizację
    # zamiast zgłaszać 'Brak nowych zmian'. Zależności, unit i usługa są
    # przywracane spójnie z tą rewizją.
    local head_rev
    echo "[INFO] Aktualizacja nie powiodła się — przywracanie poprzedniej wersji (${LOCAL_REV:0:7})..." >&2

    head_rev="$(git_cmd rev-parse HEAD 2>/dev/null || true)"
    if [ -n "$LOCAL_REV" ] && [ "$head_rev" != "$LOCAL_REV" ]; then
        if git_cmd reset --quiet --keep "$LOCAL_REV"; then
            echo "[OK] Repozytorium przywrócone do ${LOCAL_REV:0:7}." >&2
        else
            echo "[BŁĄD] Nie udało się przywrócić repozytorium do ${LOCAL_REV:0:7}!" >&2
        fi
    fi

    if [ "$DEPS_TOUCHED" = "true" ] && [ -x "${APP_DIR}/.venv/bin/pip" ]; then
        echo "[INFO] Przywracanie zależności zgodnie z requirements.txt (${LOCAL_REV:0:7})..." >&2
        if "${APP_DIR}/.venv/bin/pip" install --quiet --no-cache-dir --require-hashes -r "${APP_DIR}/requirements.txt" \
            && "${APP_DIR}/.venv/bin/pip" check >/dev/null; then
            echo "[OK] Zależności przywrócone." >&2
        else
            echo "[BŁĄD] Nie udało się przywrócić zależności — sprawdź ${APP_DIR}/.venv ręcznie!" >&2
        fi
    fi

    apply_permissions || echo "[BŁĄD] Nie udało się przywrócić uprawnień po wycofaniu aktualizacji." >&2

    if [ "$SERVICE_EXISTS" = "true" ]; then
        ( sync_systemd_unit ) || echo "[BŁĄD] Nie udało się przywrócić unitu systemd." >&2
        echo "[INFO] Uruchamianie usługi ${SERVICE_NAME} w poprzedniej wersji..." >&2
        if systemctl restart "$SERVICE_NAME"; then
            SERVICE_STOPPED="false"
        else
            echo "[BŁĄD] Nie udało się uruchomić usługi ${SERVICE_NAME} w poprzedniej wersji!" >&2
        fi
    fi
}

cleanup_on_exit() {
    local exit_code=$?
    trap - EXIT
    if [ "$exit_code" -ne 0 ] && [ "$PULL_ATTEMPTED" = "true" ] && [ "$UPDATE_OK" != "true" ]; then
        rollback_failed_update || true
    fi
    if [ "$DATA_NEEDS_PERMS" = "true" ] || [ "$SERVICE_STOPPED" = "true" ]; then
        apply_permissions || true
        DATA_NEEDS_PERMS="false"
    fi
    if [ "$SERVICE_STOPPED" = "true" ] && command -v systemctl >/dev/null 2>&1; then
        echo "[INFO] Przywracanie usługi ${SERVICE_NAME} po przerwaniu aktualizacji..." >&2
        systemctl start "$SERVICE_NAME" || true
        SERVICE_STOPPED="false"
    fi
    exit "$exit_code"
}

main() {
    if [ "$(id -u)" -ne 0 ]; then
        echo "[BŁĄD] Uruchom aktualizację jako root (np. wpisz: sudo update)" >&2
        exit 1
    fi

    validate_inputs

    if [ ! -d "${APP_DIR}/.git" ] && [ ! -L "${APP_DIR}/.git" ]; then
        echo "[BŁĄD] Nie znaleziono repozytorium Git w katalogu: ${APP_DIR}" >&2
        exit 1
    fi

    # 0. Weryfikacja własności root i uprawnień przed jakąkolwiek operacją Git / pip / systemd
    verify_app_tree_integrity

    git_cmd config core.filemode false

    echo "[INFO] Sprawdzanie aktualizacji w gałęzi '${BRANCH}' (${APP_DIR})..."
    git_cmd fetch origin "$BRANCH" --quiet

    LOCAL_REV="$(git_cmd rev-parse HEAD)"
    REMOTE_REV="$(git_cmd rev-parse "origin/${BRANCH}")"

    if [ "$LOCAL_REV" = "$REMOTE_REV" ]; then
        echo "[OK] Brak nowych zmian (HEAD=${LOCAL_REV:0:7}). Restart usługi nie jest wymagany."
        exit 0
    fi

    echo "[INFO] Wykryto nową wersję: ${LOCAL_REV:0:7} -> ${REMOTE_REV:0:7}"

    trap 'exit 130' INT
    trap 'exit 143' TERM
    trap cleanup_on_exit EXIT

    if command -v systemctl >/dev/null 2>&1 && systemctl cat "${SERVICE_NAME}.service" >/dev/null 2>&1; then
        SERVICE_EXISTS="true"
        if systemctl is-active --quiet "$SERVICE_NAME"; then
            echo "[INFO] Zatrzymywanie usługi ${SERVICE_NAME} przed wykonaniem kopii bazy danych..."
            systemctl stop "$SERVICE_NAME"
            SERVICE_STOPPED="true"
        fi
    fi

    # 1. Bezpieczny backup bazy postępów SQLite przed aktualizacją (po zatrzymaniu usługi)
    DB_FILE="${APP_DIR}/data/progress.db"
    BACKUP_DIR="${APP_DIR}/data/backups"

    if [ -L "$DB_FILE" ]; then
        echo "[BŁĄD] Bezpieczeństwo: ${DB_FILE} jest dowiązaniem symbolicznym. Przerywam!" >&2
        exit 1
    fi

    if [ -f "$DB_FILE" ]; then
        if [ -L "$BACKUP_DIR" ]; then
            echo "[BŁĄD] Bezpieczeństwo: ${BACKUP_DIR} jest dowiązaniem symbolicznym. Przerywam!" >&2
            exit 1
        fi
        mkdir -p "$BACKUP_DIR"
        if [ -n "$(find "$BACKUP_DIR" -type l -print -quit)" ]; then
            echo "[BŁĄD] Bezpieczeństwo: wykryto dowiązanie symboliczne w ${BACKUP_DIR}. Przerywam!" >&2
            exit 1
        fi
        chown root:root "$BACKUP_DIR"
        chmod 0700 "$BACKUP_DIR"

        TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
        BACKUP_FILE="${BACKUP_DIR}/progress-${TIMESTAMP}.db"
        if [ -e "$BACKUP_FILE" ] || [ -L "$BACKUP_FILE" ]; then
            BACKUP_FILE="${BACKUP_DIR}/progress-${TIMESTAMP}-$$.db"
        fi

        DATA_NEEDS_PERMS="true"
        if command -v sqlite3 >/dev/null 2>&1; then
            sqlite3 "$DB_FILE" ".backup '${BACKUP_FILE}'"
        else
            cp --no-dereference -p "$DB_FILE" "$BACKUP_FILE"
        fi
        chown root:root "$BACKUP_FILE"
        chmod 0600 "$BACKUP_FILE"
        if [ -L "$BACKUP_FILE" ] || [ "$(stat -c '%u:%g %a' "$BACKUP_FILE")" != "0:0 600" ]; then
            echo "[BŁĄD] Bezpieczeństwo: nieprawidłowe uprawnienia pliku backupu ${BACKUP_FILE}." >&2
            exit 1
        fi
        apply_permissions
        DATA_NEEDS_PERMS="false"
        echo "[OK] Utworzono backup bazy danych: ${BACKUP_FILE}"

        # Retencja maksymalnie MAX_BACKUPS (domyślnie 5) najnowszych kopii
        mapfile -t OLD_BACKUPS < <(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'progress-*.db' -printf '%T@ %p\n' 2>/dev/null | sort -rn | tail -n +"$((MAX_BACKUPS + 1))" | cut -d' ' -f2- || true)
        if [ "${#OLD_BACKUPS[@]}" -gt 0 ]; then
            for old_file in "${OLD_BACKUPS[@]}"; do
                if [ -n "$old_file" ] && [ ! -L "$old_file" ] && [ -f "$old_file" ]; then
                    rm -f "$old_file"
                    echo "[INFO] Usunięto stary backup: ${old_file}"
                fi
            done
        fi
    fi

    # 2. Sprawdzenie czy zmienił się plik requirements.txt
    REQ_CHANGED="false"
    if git_cmd diff --name-only "$LOCAL_REV" "$REMOTE_REV" -- requirements.txt | grep -qx "requirements.txt"; then
        REQ_CHANGED="true"
    fi

    # 3. Aktualizacja kodu źródłowego (fast-forward only)
    echo "[INFO] Pobieranie zmian (git pull --ff-only origin ${BRANCH})..."
    PULL_ATTEMPTED="true"
    git_cmd pull --ff-only origin "$BRANCH"

    # 4. Aktualizacja zależności Pythona jeśli trzeba lub brak .venv
    if [ ! -x "${APP_DIR}/.venv/bin/pip" ]; then
        echo "[INFO] Odtwarzanie środowiska wirtualnego .venv..."
        if [ -L "${APP_DIR}/.venv" ]; then
            echo "[BŁĄD] Bezpieczeństwo: ${APP_DIR}/.venv jest dowiązaniem symbolicznym. Przerywam!" >&2
            exit 1
        fi
        DEPS_TOUCHED="true"
        python3 -m venv "${APP_DIR}/.venv"
        REQ_CHANGED="true"
    fi

    if [ "$REQ_CHANGED" = "true" ]; then
        verify_root_owned_path "${APP_DIR}/requirements.txt" "requirements.txt"
        verify_root_owned_path "${APP_DIR}/.venv" ".venv"
        DEPS_TOUCHED="true"
        echo "[INFO] Wykryto zmiany w requirements.txt — aktualizacja pakietów..."
        if ! "${APP_DIR}/.venv/bin/pip" install --quiet --no-cache-dir --upgrade "pip>=26.2" "setuptools>=84.1.0"; then
            echo "[BŁĄD] Aktualizacja pip/setuptools nie powiodła się!" >&2
            exit 1
        fi
        if ! "${APP_DIR}/.venv/bin/pip" install --quiet --no-cache-dir --require-hashes -r "${APP_DIR}/requirements.txt"; then
            echo "[BŁĄD] Instalacja zależności Pythona nie powiodła się!" >&2
            exit 1
        fi
        if ! "${APP_DIR}/.venv/bin/pip" check >/dev/null; then
            echo "[BŁĄD] Weryfikacja spójności pakietów (pip check) nie powiodła się!" >&2
            exit 1
        fi
    else
        echo "[INFO] Brak zmian w requirements.txt — pomijam reinstalację pakietów."
    fi

    # 5. Uprawnienia plików, skryptów oraz komendy globalnej 'update'
    apply_permissions

    if [ ! -x /usr/local/bin/update ] && [ "$(id -u)" -eq 0 ]; then
        rm -f /usr/local/bin/update
        cat <<EOF > /usr/local/bin/update
#!/usr/bin/env bash
export APP_DIR="${APP_DIR}"
export BRANCH="${BRANCH}"
export SERVICE_NAME="${SERVICE_NAME}"
export APP_USER="${APP_USER}"
exec "${APP_DIR}/deploy/proxmox-lxc/update.sh" "\$@"
EOF
        chown root:root /usr/local/bin/update
        chmod 0755 /usr/local/bin/update
        ln -sf /usr/local/bin/update /usr/local/bin/elektryk-update
    fi

    # 6. Synchronizacja unitu systemd, restart usługi i kontrola zdrowia
    if [ "$SERVICE_EXISTS" = "true" ]; then
        sync_systemd_unit

        echo "[INFO] Uruchamianie usługi ${SERVICE_NAME}..."
        systemctl restart "$SERVICE_NAME"
        SERVICE_STOPPED="false"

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

    UPDATE_OK="true"
}

main "$@"
