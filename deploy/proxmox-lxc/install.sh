#!/usr/bin/env bash
# ==============================================================================
# Elektryk SEP G1 (2026) - Instalator dla kontenera Proxmox LXC (Debian 12 / Ubuntu 22.04+)
# Uruchamiać jako root wewnątrz kontenera LXC.
# ==============================================================================

set -euo pipefail
umask 022

APP_DIR="${APP_DIR:-/opt/elektryk-sep}"
REPO_URL="${REPO_URL:-https://github.com/rehaoauth-jpg/ElektrykSEP.git}"
BRANCH="${BRANCH:-main}"
APP_USER="${APP_USER:-elektryk}"
SERVICE_NAME="${SERVICE_NAME:-elektryk-sep}"

for arg in "$@"; do
    case "$arg" in
        --no-auto-update)
            # Domyślne zachowanie (zachowane dla kompatybilności wstecznej)
            ;;
        --auto-update)
            echo "[BŁĄD] Automatyczne aktualizacje niezweryfikowanego kodu jako root zostały wyłączone ze względów bezpieczeństwa." >&2
            echo "       Uruchamiaj ręcznie 'update' jako root lub jawnie skonfiguruj opcjonalny timer po weryfikacji źródeł i podpisów." >&2
            exit 1
            ;;
        -h|--help)
            echo "Użycie: $0 [--no-auto-update]"
            echo "Zmienne środowiskowe: APP_DIR=/opt/elektryk-sep BRANCH=main APP_USER=elektryk"
            echo "Uwaga: Automatyczny timer (elektryk-sep-update.timer) jest domyślnie WYŁĄCZONY."
            exit 0
            ;;
        *)
            echo "[OSTRZEŻENIE] Nieznana opcja: $arg" >&2
            ;;
    esac
done

echo "========================================================================"
echo "  Elektryk SEP G1 (2026) - Instalacja w kontenerze Proxmox LXC"
echo "========================================================================"

# 1. Sprawdzenie uprawnień root i walidacja parametrów
if [ "$(id -u)" -ne 0 ]; then
    echo "[BŁĄD] Ten skrypt musi być uruchomiony jako root (np. sudo $0)." >&2
    exit 1
fi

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
if [ -L "$APP_DIR" ]; then
    echo "[BŁĄD] Bezpieczeństwo: APP_DIR (${APP_DIR}) nie może być dowiązaniem symbolicznym." >&2
    exit 1
fi
if [[ ! "$BRANCH" =~ ^[a-zA-Z0-9_./-]+$ ]] || [[ "$BRANCH" == -* ]]; then
    echo "[BŁĄD] Nieprawidłowa nazwa gałęzi BRANCH: '${BRANCH}'." >&2
    exit 1
fi
if [[ ! "$REPO_URL" =~ ^https://[a-zA-Z0-9._/:@-]+$ ]]; then
    echo "[BŁĄD] Nieprawidłowy adres repozytorium REPO_URL (wymagane https://): '${REPO_URL}'." >&2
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

# 2. Instalacja wymaganych pakietów systemowych
echo "[1/6] Instalacja pakietów systemowych (git, python3, venv, pip, curl, sqlite3)..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
    git \
    python3 \
    python3-venv \
    python3-pip \
    curl \
    sqlite3 \
    ca-certificates

# 3. Tworzenie użytkownika systemowego bez dostępu do powłoki
echo "[2/6] Konfiguracja użytkownika systemowego '${APP_USER}'..."
NOLOGIN_SHELL="/usr/sbin/nologin"
if [ ! -x "$NOLOGIN_SHELL" ]; then
    NOLOGIN_SHELL="/sbin/nologin"
fi

if ! id -u "$APP_USER" >/dev/null 2>&1; then
    useradd --system --no-create-home --shell "$NOLOGIN_SHELL" "$APP_USER"
    echo "      Utworzono użytkownika systemowego '${APP_USER}'."
else
    echo "      Użytkownik '${APP_USER}' już istnieje."
fi

# 4. Pobranie lub aktualizacja repozytorium z GitHuba (własność root:root)
echo "[3/6] Pobieranie kodu źródłowego z ${REPO_URL} (gałąź: ${BRANCH})..."
if [ -e "${APP_DIR}/.git" ]; then
    if [ -L "${APP_DIR}/.git" ] || [ ! -d "${APP_DIR}/.git" ]; then
        echo "[BŁĄD] Bezpieczeństwo: ${APP_DIR}/.git nie jest prawidłowym katalogiem." >&2
        exit 1
    fi
    echo "      Katalog ${APP_DIR} już istnieje — pobieranie najnowszych zmian..."
    # Przywrócenie własności root:root przed operacjami Git (migracja ze starszych instalacji)
    chown root:root "$APP_DIR"
    find "$APP_DIR" -mindepth 1 -maxdepth 1 ! -name data -exec chown -R -h root:root {} +
    git -c safe.directory="$APP_DIR" -c core.hooksPath=/dev/null -C "$APP_DIR" config core.filemode false
    git -c safe.directory="$APP_DIR" -c core.hooksPath=/dev/null -C "$APP_DIR" fetch origin "$BRANCH"
    git -c safe.directory="$APP_DIR" -c core.hooksPath=/dev/null -C "$APP_DIR" checkout "$BRANCH"
    git -c safe.directory="$APP_DIR" -c core.hooksPath=/dev/null -C "$APP_DIR" pull --ff-only origin "$BRANCH"
else
    mkdir -p "$(dirname "$APP_DIR")"
    git -c core.hooksPath=/dev/null clone --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
    git -c safe.directory="$APP_DIR" -c core.hooksPath=/dev/null -C "$APP_DIR" config core.filemode false
fi

# 5. Konfiguracja środowiska wirtualnego Pythona i instalacja zależności (jako root)
echo "[4/6] Tworzenie środowiska .venv i instalacja zależności..."
if [ -L "${APP_DIR}/.venv" ]; then
    echo "[BŁĄD] Bezpieczeństwo: ${APP_DIR}/.venv jest dowiązaniem symbolicznym." >&2
    exit 1
fi
if [ ! -d "${APP_DIR}/.venv" ]; then
    python3 -m venv "${APP_DIR}/.venv"
fi
"${APP_DIR}/.venv/bin/pip" install --quiet --upgrade "pip>=26.2" "setuptools>=84.1.0"
"${APP_DIR}/.venv/bin/pip" install --quiet --no-cache-dir --require-hashes -r "${APP_DIR}/requirements.txt"
"${APP_DIR}/.venv/bin/pip" check >/dev/null

# Najmniejsze uprawnienia:
# - $APP_DIR, .git/, .venv/, deploy/, kod aplikacji oraz data/questions.json -> root:root
# - data/backups/ -> root:root (0700)
# - ${APP_USER} ma prawo zapisu WYŁĄCZNIE do ${APP_DIR}/data (baza progress.db i .session_secret)
if [ -L "${APP_DIR}/data" ]; then
    echo "[BŁĄD] Bezpieczeństwo: ${APP_DIR}/data jest dowiązaniem symbolicznym." >&2
    exit 1
fi
mkdir -p "${APP_DIR}/data/backups"
if [ -L "${APP_DIR}/data/backups" ]; then
    echo "[BŁĄD] Bezpieczeństwo: ${APP_DIR}/data/backups jest dowiązaniem symbolicznym." >&2
    exit 1
fi
if [ -n "$(find "${APP_DIR}/data/backups" -type l -print -quit)" ]; then
    echo "[BŁĄD] Bezpieczeństwo: wykryto dowiązanie symboliczne w ${APP_DIR}/data/backups." >&2
    exit 1
fi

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

chown "${APP_USER}:${APP_USER}" "${APP_DIR}/data"
chmod 0750 "${APP_DIR}/data"
find "${APP_DIR}/data" -maxdepth 1 -type f ! -name "questions.json" -exec chown "${APP_USER}:${APP_USER}" {} +
find "${APP_DIR}/data" -maxdepth 1 -type f ! -name "questions.json" -exec chmod 0640 {} +
if [ -f "${APP_DIR}/data/.session_secret" ] && [ ! -L "${APP_DIR}/data/.session_secret" ]; then
    chmod 0600 "${APP_DIR}/data/.session_secret"
fi

if [ -f "${APP_DIR}/data/questions.json" ] && [ ! -L "${APP_DIR}/data/questions.json" ]; then
    chown root:root "${APP_DIR}/data/questions.json"
    chmod 0644 "${APP_DIR}/data/questions.json"
fi

chown -R root:root "${APP_DIR}/data/backups"
chmod 0700 "${APP_DIR}/data/backups"
find "${APP_DIR}/data/backups" -type f -exec chmod 0600 {} +

# Utworzenie globalnej komendy 'update' oraz 'elektryk-update' w /usr/local/bin (tylko root)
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

# 6. Instalacja i uruchomienie usługi aplikacji systemd
echo "[5/6] Konfiguracja usługi systemd (${SERVICE_NAME}.service)..."
UNIT_SRC_DIR="${APP_DIR}/deploy/proxmox-lxc"

# Kopiowanie unitu aplikacji z podstawieniem APP_DIR / APP_USER
sed -e "s|/opt/elektryk-sep|${APP_DIR}|g" \
    -e "s|^User=elektryk$|User=${APP_USER}|" \
    -e "s|^Group=elektryk$|Group=${APP_USER}|" \
    "${UNIT_SRC_DIR}/elektryk-sep.service" > "/etc/systemd/system/${SERVICE_NAME}.service"
chown root:root "/etc/systemd/system/${SERVICE_NAME}.service"
chmod 0644 "/etc/systemd/system/${SERVICE_NAME}.service"

# Bezpieczeństwo: opcjonalny timer elektryk-sep-update.timer NIE jest instalowany ani włączany automatycznie.
# Usunięcie ewentualnych jednostek automatycznych z poprzednich wersji instalatora.
systemctl disable --now "${SERVICE_NAME}-update.timer" >/dev/null 2>&1 || true
systemctl disable --now "${SERVICE_NAME}-update.service" >/dev/null 2>&1 || true
rm -f "/etc/systemd/system/${SERVICE_NAME}-update.timer" "/etc/systemd/system/${SERVICE_NAME}-update.service"

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}.service"
systemctl restart "${SERVICE_NAME}.service"
echo "      Automatyczne aktualizacje (elektryk-sep-update.timer) są WYŁĄCZONE domyślnie (aktualizuj ręcznie jako root: 'update')."

# 7. Weryfikacja działania API
echo "[6/6] Weryfikacja uruchomienia usługi (/api/health)..."
HEALTH_OK="false"
for _ in $(seq 1 15); do
    if curl -sf "http://127.0.0.1:8080/api/health" >/dev/null 2>&1; then
        HEALTH_OK="true"
        break
    fi
    sleep 1
done

LXC_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
if [ -z "$LXC_IP" ]; then
    LXC_IP="<IP-KONTENERA>"
fi

echo ""
echo "========================================================================"
if [ "$HEALTH_OK" = "true" ]; then
    echo "  ✅ Instalacja zakończona sukcesem! Aplikacja działa."
else
    echo "  ⚠️  Usługa uruchomiona, ale /api/health jeszcze nie odpowiedział."
    echo "      Sprawdź logi: journalctl -u ${SERVICE_NAME} -n 50"
fi
echo "  🔒 Nasłuch domyślny: http://127.0.0.1:8080 (reverse proxy / tunel; BIND_HOST=0.0.0.0 w ${APP_DIR}/.env dla LAN IP ${LXC_IP})"
echo "  📖 Dokumentacja /docs: domyślnie wyłączona (ENABLE_DOCS=false)"
echo "  🗄️  Baza postępów:    ${APP_DIR}/data/progress.db (właściciel: ${APP_USER})"
echo "  🔒 Katalog kodu:      ${APP_DIR} (właściciel: root:root)"
echo "  🔄 Ręczna aktualizacja (jako root): wpisz 'update' (lub ${APP_DIR}/deploy/proxmox-lxc/update.sh)"
echo "========================================================================"
