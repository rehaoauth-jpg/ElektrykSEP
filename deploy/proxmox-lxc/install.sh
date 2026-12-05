#!/usr/bin/env bash
# ==============================================================================
# Elektryk SEP G1 (2026) - Instalator dla kontenera Proxmox LXC (Debian 12 / Ubuntu 22.04+)
# Uruchamiać jako root wewnątrz kontenera LXC.
# ==============================================================================

set -euo pipefail

APP_DIR="${APP_DIR:-/opt/elektryk-sep}"
REPO_URL="${REPO_URL:-https://github.com/rehaoauth-jpg/ElektrykSEP.git}"
BRANCH="${BRANCH:-main}"
APP_USER="${APP_USER:-elektryk}"
SERVICE_NAME="${SERVICE_NAME:-elektryk-sep}"
ENABLE_AUTO_UPDATE="true"

for arg in "$@"; do
    case "$arg" in
        --no-auto-update)
            ENABLE_AUTO_UPDATE="false"
            ;;
        --auto-update)
            ENABLE_AUTO_UPDATE="true"
            ;;
        -h|--help)
            echo "Użycie: $0 [--auto-update | --no-auto-update]"
            echo "Zmienne środowiskowe: APP_DIR=/opt/elektryk-sep BRANCH=main APP_USER=elektryk"
            exit 0
            ;;
        *)
            echo "[OSTRZEŻENIE] Nieznana opcja: $arg"
            ;;
    esac
done

echo "========================================================================"
echo "  Elektryk SEP G1 (2026) - Instalacja w kontenerze Proxmox LXC"
echo "========================================================================"

# 1. Sprawdzenie uprawnień root
if [ "$(id -u)" -ne 0 ]; then
    echo "[BŁĄD] Ten skrypt musi być uruchomiony jako root (np. sudo $0)." >&2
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

# 4. Pobranie lub aktualizacja repozytorium z GitHuba
echo "[3/6] Pobieranie kodu źródłowego z ${REPO_URL} (gałąź: ${BRANCH})..."
if [ -d "${APP_DIR}/.git" ]; then
    echo "      Katalog ${APP_DIR} już istnieje — pobieranie najnowszych zmian..."
    git -c safe.directory="$APP_DIR" -C "$APP_DIR" fetch origin "$BRANCH"
    git -c safe.directory="$APP_DIR" -C "$APP_DIR" checkout "$BRANCH"
    git -c safe.directory="$APP_DIR" -C "$APP_DIR" pull --ff-only origin "$BRANCH"
else
    mkdir -p "$(dirname "$APP_DIR")"
    git clone --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi

# 5. Konfiguracja środowiska wirtualnego Pythona i instalacja zależności
echo "[4/6] Tworzenie środowiska .venv i instalacja zależności..."
if [ ! -d "${APP_DIR}/.venv" ]; then
    python3 -m venv "${APP_DIR}/.venv"
fi
"${APP_DIR}/.venv/bin/pip" install --quiet --upgrade pip
"${APP_DIR}/.venv/bin/pip" install --quiet --no-cache-dir -r "${APP_DIR}/requirements.txt"

mkdir -p "${APP_DIR}/data/backups"
chmod +x "${APP_DIR}/deploy/proxmox-lxc/install.sh" "${APP_DIR}/deploy/proxmox-lxc/update.sh"
chown -R "${APP_USER}:${APP_USER}" "$APP_DIR"

# Utworzenie globalnej komendy 'update' oraz 'elektryk-update' w /usr/local/bin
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

# 6. Instalacja i uruchomienie usług systemd
echo "[5/6] Konfiguracja usług systemd (${SERVICE_NAME}.service)..."
UNIT_SRC_DIR="${APP_DIR}/deploy/proxmox-lxc"

# Kopiowanie unitów z ewentualnym podstawieniem niestandardowego APP_DIR / APP_USER
sed -e "s|/opt/elektryk-sep|${APP_DIR}|g" \
    -e "s|^User=elektryk$|User=${APP_USER}|" \
    -e "s|^Group=elektryk$|Group=${APP_USER}|" \
    "${UNIT_SRC_DIR}/elektryk-sep.service" > "/etc/systemd/system/${SERVICE_NAME}.service"

sed -e "s|/opt/elektryk-sep|${APP_DIR}|g" \
    "${UNIT_SRC_DIR}/elektryk-sep-update.service" > "/etc/systemd/system/${SERVICE_NAME}-update.service"

sed -e "s|elektryk-sep-update.service|${SERVICE_NAME}-update.service|g" \
    "${UNIT_SRC_DIR}/elektryk-sep-update.timer" > "/etc/systemd/system/${SERVICE_NAME}-update.timer"

systemctl daemon-reload
systemctl enable --now "${SERVICE_NAME}.service"

if [ "$ENABLE_AUTO_UPDATE" = "true" ]; then
    systemctl enable --now "${SERVICE_NAME}-update.timer"
    echo "      Automatyczne aktualizacje co 15 min (${SERVICE_NAME}-update.timer) zostały WŁĄCZONE."
else
    systemctl disable --now "${SERVICE_NAME}-update.timer" >/dev/null 2>&1 || true
    echo "      Automatyczne aktualizacje zostały WYŁĄCZONE (--no-auto-update)."
fi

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
echo "  🌐 Adres aplikacji:   http://${LXC_IP}:8080"
echo "  📖 Dokumentacja API:  http://${LXC_IP}:8080/docs"
echo "  🗄️  Baza postępów:    ${APP_DIR}/data/progress.db"
echo "  🔄 Ręczna aktualizacja: wpisz po prostu 'update' (lub ${APP_DIR}/deploy/proxmox-lxc/update.sh)"
echo "========================================================================"
