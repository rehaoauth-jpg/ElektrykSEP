#!/usr/bin/env bash
# ==============================================================================
# Elektryk SEP G1 (2026) - Proxmox VE LXC Creator & Installer
# Uruchamiać jako root bezpośrednio z głównego terminala hosta Proxmox VE:
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/rehaoauth-jpg/ElektrykSEP/main/deploy/proxmox-lxc/ct-elektryk-sep.sh)"
# Tryb bezobsługowy:
#   curl -fsSL https://raw.githubusercontent.com/rehaoauth-jpg/ElektrykSEP/main/deploy/proxmox-lxc/ct-elektryk-sep.sh | bash -s -- --default
# ==============================================================================

set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/rehaoauth-jpg/ElektrykSEP.git}"
BRANCH="${BRANCH:-main}"
APP_DIR="${APP_DIR:-/opt/elektryk-sep}"

USE_DEFAULTS="false"
for arg in "$@"; do
    case "$arg" in
        --default|-y|--yes)
            USE_DEFAULTS="true"
            ;;
        -h|--help)
            cat <<'USAGE'
Użycie: ct-elektryk-sep.sh [--default | -y]

Opcje:
  --default, -y   Tryb bezobsługowy (automatyczne wykrycie CTID, storage i sieci)
  -h, --help      Wyświetla tę pomoc

Zmienne środowiskowe (opcjonalne nadpisanie):
  CTID, CT_HOSTNAME, CT_CORES, CT_RAM, CT_DISK, CT_BRIDGE, CT_IP, CT_GATEWAY,
  CT_VLAN, CT_STORAGE, CT_TEMPLATE_STORAGE, ENABLE_AUTO_UPDATE
USAGE
            exit 0
            ;;
        *)
            echo "[OSTRZEŻENIE] Nieznana opcja: $arg" >&2
            ;;
    esac
done

# 1. Sprawdzenie uprawnień root i środowiska Proxmox VE
if [ "$(id -u)" -ne 0 ]; then
    echo "[BŁĄD] Ten skrypt musi być uruchomiony jako root na hoście Proxmox VE." >&2
    exit 1
fi

for cmd in pct pvesm pveam; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "[BŁĄD] Nie znaleziono narzędzia '${cmd}'. Uruchom skrypt na głównym hoście Proxmox VE (PVE)." >&2
        exit 1
    fi
done

# 2. Funkcje automatycznego wykrywania parametrów PVE
get_next_ctid() {
    local next_id=""
    if command -v pvesh >/dev/null 2>&1; then
        next_id="$(pvesh get /cluster/nextid 2>/dev/null || true)"
    fi
    if [[ "$next_id" =~ ^[0-9]+$ ]]; then
        echo "$next_id"
        return 0
    fi

    local candidate=100
    local existing_ids
    existing_ids="$(pct list 2>/dev/null | awk 'NR>1 {print $1}'; qm list 2>/dev/null | awk 'NR>1 {print $1}' || true)"
    while echo "$existing_ids" | grep -qx "$candidate"; do
        candidate=$((candidate + 1))
    done
    echo "$candidate"
}

detect_storage_for_content() {
    local content_type="$1"
    local found=""
    found="$(pvesm status -content "$content_type" 2>/dev/null | awk 'NR>1 && $2=="active" {print $1; exit}' || true)"
    if [ -z "$found" ]; then
        found="$(pvesm status -content "$content_type" 2>/dev/null | awk 'NR>1 {print $1; exit}' || true)"
    fi
    echo "$found"
}

detect_default_bridge() {
    local br=""
    br="$(ip -o link show type bridge 2>/dev/null | awk -F': ' '{print $2}' | grep -E '^vmbr[0-9]+' | head -n1 || true)"
    if [ -z "$br" ] && [ -f /etc/network/interfaces ]; then
        br="$(grep -oE 'vmbr[0-9]+' /etc/network/interfaces | head -n1 || true)"
    fi
    echo "${br:-vmbr0}"
}

# 3. Wartości domyślne (z poszanowaniem zmiennych środowiskowych)
CTID="${CTID:-$(get_next_ctid)}"
CT_HOSTNAME="${CT_HOSTNAME:-elektryk-sep}"
CT_CORES="${CT_CORES:-1}"
CT_RAM="${CT_RAM:-512}"
CT_DISK="${CT_DISK:-4}"
CT_BRIDGE="${CT_BRIDGE:-$(detect_default_bridge)}"
CT_IP="${CT_IP:-dhcp}"
CT_GATEWAY="${CT_GATEWAY:-}"
CT_VLAN="${CT_VLAN:-}"
CT_STORAGE="${CT_STORAGE:-$(detect_storage_for_content rootdir)}"
CT_TEMPLATE_STORAGE="${CT_TEMPLATE_STORAGE:-$(detect_storage_for_content vztmpl)}"
ENABLE_AUTO_UPDATE="${ENABLE_AUTO_UPDATE:-true}"

# 4. Tryb interaktywny (whiptail lub fallback tekstowy read)
run_whiptail_wizard() {
    local mode_choice
    mode_choice="$(whiptail --title "Elektryk SEP G1 (2026) - Proxmox LXC" \
        --menu "Wybierz tryb konfiguracji kontenera LXC:" 14 70 2 \
        "default" "Domyślne ustawienia (CT ${CTID}, ${CT_CORES} vCPU, ${CT_RAM}MB, ${CT_DISK}GB, DHCP)" \
        "advanced" "Zaawansowana konfiguracja (własne CTID, IP, storage, zasoby)" \
        3>&1 1>&2 2>&3 </dev/tty)" || exit 0

    if [ "$mode_choice" = "default" ]; then
        return 0
    fi

    CTID="$(whiptail --title "Konfiguracja LXC" --inputbox "Numer kontenera (CTID):" 9 60 "$CTID" 3>&1 1>&2 2>&3 </dev/tty)" || exit 0
    CT_HOSTNAME="$(whiptail --title "Konfiguracja LXC" --inputbox "Nazwa hosta (hostname):" 9 60 "$CT_HOSTNAME" 3>&1 1>&2 2>&3 </dev/tty)" || exit 0
    CT_CORES="$(whiptail --title "Konfiguracja LXC" --inputbox "Liczba rdzeni CPU:" 9 60 "$CT_CORES" 3>&1 1>&2 2>&3 </dev/tty)" || exit 0
    CT_RAM="$(whiptail --title "Konfiguracja LXC" --inputbox "Pamięć RAM (MB):" 9 60 "$CT_RAM" 3>&1 1>&2 2>&3 </dev/tty)" || exit 0
    CT_DISK="$(whiptail --title "Konfiguracja LXC" --inputbox "Rozmiar dysku (GB):" 9 60 "$CT_DISK" 3>&1 1>&2 2>&3 </dev/tty)" || exit 0
    CT_STORAGE="$(whiptail --title "Konfiguracja LXC" --inputbox "Storage dla kontenera (rootdir):" 9 60 "$CT_STORAGE" 3>&1 1>&2 2>&3 </dev/tty)" || exit 0
    CT_TEMPLATE_STORAGE="$(whiptail --title "Konfiguracja LXC" --inputbox "Storage dla szablonów (vztmpl):" 9 60 "$CT_TEMPLATE_STORAGE" 3>&1 1>&2 2>&3 </dev/tty)" || exit 0
    CT_BRIDGE="$(whiptail --title "Konfiguracja Sieci" --inputbox "Mostek sieciowy (Bridge):" 9 60 "$CT_BRIDGE" 3>&1 1>&2 2>&3 </dev/tty)" || exit 0
    CT_IP="$(whiptail --title "Konfiguracja Sieci" --inputbox "Adres IP ('dhcp' lub np. 192.168.1.50/24):" 9 60 "$CT_IP" 3>&1 1>&2 2>&3 </dev/tty)" || exit 0

    if [ "$CT_IP" != "dhcp" ]; then
        CT_GATEWAY="$(whiptail --title "Konfiguracja Sieci" --inputbox "Brama domyślna (Gateway, np. 192.168.1.1):" 9 60 "$CT_GATEWAY" 3>&1 1>&2 2>&3 </dev/tty)" || exit 0
    fi

    CT_VLAN="$(whiptail --title "Konfiguracja Sieci" --inputbox "VLAN Tag (zostaw puste jeśli brak):" 9 60 "$CT_VLAN" 3>&1 1>&2 2>&3 </dev/tty)" || exit 0

    if whiptail --title "Auto-Aktualizacja" --yesno "Czy włączyć automatyczne aktualizacje z GitHuba co 15 minut (systemd timer)?" 9 65 </dev/tty; then
        ENABLE_AUTO_UPDATE="true"
    else
        ENABLE_AUTO_UPDATE="false"
    fi
}

run_text_wizard() {
    local tty_in="/dev/stdin"
    if [ -r /dev/tty ]; then
        tty_in="/dev/tty"
    fi

    echo "========================================================================"
    echo "  Elektryk SEP G1 (2026) - Tworzenie kontenera Proxmox LXC"
    echo "========================================================================"
    echo "  Wykryte ustawienia domyślne:"
    echo "    CTID: ${CTID} | Hostname: ${CT_HOSTNAME} | CPU: ${CT_CORES} | RAM: ${CT_RAM}MB | Dysk: ${CT_DISK}GB"
    echo "    Storage: ${CT_STORAGE} | Szablony: ${CT_TEMPLATE_STORAGE} | Bridge: ${CT_BRIDGE} | IP: ${CT_IP}"
    echo ""
    read -r -p "Użyć domyślnych ustawień? [T/n]: " use_def <"$tty_in" || use_def="T"
    if [[ "$use_def" =~ ^[nN]$ ]]; then
        read -r -p "CTID [${CTID}]: " ans <"$tty_in"; CTID="${ans:-$CTID}"
        read -r -p "Hostname [${CT_HOSTNAME}]: " ans <"$tty_in"; CT_HOSTNAME="${ans:-$CT_HOSTNAME}"
        read -r -p "CPU Cores [${CT_CORES}]: " ans <"$tty_in"; CT_CORES="${ans:-$CT_CORES}"
        read -r -p "RAM (MB) [${CT_RAM}]: " ans <"$tty_in"; CT_RAM="${ans:-$CT_RAM}"
        read -r -p "Dysk (GB) [${CT_DISK}]: " ans <"$tty_in"; CT_DISK="${ans:-$CT_DISK}"
        read -r -p "Storage rootdir [${CT_STORAGE}]: " ans <"$tty_in"; CT_STORAGE="${ans:-$CT_STORAGE}"
        read -r -p "Storage vztmpl [${CT_TEMPLATE_STORAGE}]: " ans <"$tty_in"; CT_TEMPLATE_STORAGE="${ans:-$CT_TEMPLATE_STORAGE}"
        read -r -p "Bridge [${CT_BRIDGE}]: " ans <"$tty_in"; CT_BRIDGE="${ans:-$CT_BRIDGE}"
        read -r -p "IP ('dhcp' lub CIDR np. 192.168.1.50/24) [${CT_IP}]: " ans <"$tty_in"; CT_IP="${ans:-$CT_IP}"
        if [ "$CT_IP" != "dhcp" ]; then
            read -r -p "Gateway [${CT_GATEWAY}]: " ans <"$tty_in"; CT_GATEWAY="${ans:-$CT_GATEWAY}"
        fi
        read -r -p "VLAN Tag (opcjonalnie) [${CT_VLAN}]: " ans <"$tty_in"; CT_VLAN="${ans:-$CT_VLAN}"
        read -r -p "Automatyczne aktualizacje z GitHuba co 15 min? [T/n]: " ans <"$tty_in"
        if [[ "$ans" =~ ^[nN]$ ]]; then
            ENABLE_AUTO_UPDATE="false"
        else
            ENABLE_AUTO_UPDATE="true"
        fi
    fi
}

if [ "$USE_DEFAULTS" != "true" ] && { [ -t 0 ] || [ -e /dev/tty ]; }; then
    if command -v whiptail >/dev/null 2>&1 && [ -e /dev/tty ]; then
        run_whiptail_wizard
    else
        run_text_wizard
    fi
fi

# 5. Walidacja wykrytych/podanych parametrów
if [ -z "$CT_STORAGE" ]; then
    echo "[BŁĄD] Nie znaleziono aktywnego storage dla zawartości 'rootdir'. Ustaw CT_STORAGE." >&2
    exit 1
fi

if [ -z "$CT_TEMPLATE_STORAGE" ]; then
    echo "[BŁĄD] Nie znaleziono aktywnego storage dla szablonów 'vztmpl'. Ustaw CT_TEMPLATE_STORAGE." >&2
    exit 1
fi

if pct status "$CTID" >/dev/null 2>&1; then
    echo "[BŁĄD] Kontener o CTID=${CTID} już istnieje!" >&2
    exit 1
fi

echo "========================================================================"
echo "  Tworzenie LXC CTID=${CTID} (${CT_HOSTNAME})"
echo "  Zasoby: ${CT_CORES} vCPU, ${CT_RAM} MB RAM, ${CT_DISK} GB na '${CT_STORAGE}'"
echo "  Sieć: bridge=${CT_BRIDGE}, ip=${CT_IP}${CT_VLAN:+, vlan=${CT_VLAN}}"
echo "========================================================================"

# 6. Pobranie najnowszego szablonu Debian 12
echo "[1/5] Aktualizacja listy szablonów Proxmox (pveam update)..."
pveam update >/dev/null

TEMPLATE_NAME="$(pveam available --section system | awk '/debian-12-standard/ {print $2}' | sort -V | tail -n1 || true)"
if [ -z "$TEMPLATE_NAME" ]; then
    echo "[BŁĄD] Nie udało się znaleźć szablonu 'debian-12-standard' w pveam." >&2
    exit 1
fi

if ! pveam list "$CT_TEMPLATE_STORAGE" 2>/dev/null | grep -q "$TEMPLATE_NAME"; then
    echo "[2/5] Pobieranie szablonu ${TEMPLATE_NAME} do '${CT_TEMPLATE_STORAGE}'..."
    pveam download "$CT_TEMPLATE_STORAGE" "$TEMPLATE_NAME"
else
    echo "[2/5] Szablon ${TEMPLATE_NAME} jest już w cache ('${CT_TEMPLATE_STORAGE}')."
fi

TEMPLATE_VOL="${CT_TEMPLATE_STORAGE}:vztmpl/${TEMPLATE_NAME}"

# 7. Utworzenie nieuprzywilejowanego kontenera LXC
echo "[3/5] Tworzenie nieuprzywilejowanego kontenera LXC ${CTID}..."
NET0="name=eth0,bridge=${CT_BRIDGE},ip=${CT_IP}"
if [ "$CT_IP" != "dhcp" ] && [ -n "$CT_GATEWAY" ]; then
    NET0="${NET0},gw=${CT_GATEWAY}"
fi
if [ -n "$CT_VLAN" ]; then
    NET0="${NET0},tag=${CT_VLAN}"
fi

pct create "$CTID" "$TEMPLATE_VOL" \
    --hostname "$CT_HOSTNAME" \
    --cores "$CT_CORES" \
    --memory "$CT_RAM" \
    --swap 512 \
    --rootfs "${CT_STORAGE}:${CT_DISK}" \
    --net0 "$NET0" \
    --unprivileged 1 \
    --features nesting=1 \
    --onboot 1 \
    --ostype debian \
    --arch amd64 \
    --start 0

# 8. Uruchomienie kontenera i oczekiwanie na sieć
echo "[4/5] Uruchamianie kontenera ${CTID} i oczekiwanie na sieć..."
pct start "$CTID"

for _ in $(seq 1 30); do
    if pct exec "$CTID" -- test -d /run/systemd/system >/dev/null 2>&1; then
        break
    fi
    sleep 1
done

NET_READY="false"
for _ in $(seq 1 30); do
    if pct exec "$CTID" -- getent hosts github.com >/dev/null 2>&1; then
        NET_READY="true"
        break
    fi
    sleep 2
done

if [ "$NET_READY" != "true" ]; then
    echo "[OSTRZEŻENIE] Kontener nie rozwiązał jeszcze nazwy github.com — próba kontynuacji instalacji..."
fi

# 9. Instalacja aplikacji wewnątrz kontenera
echo "[5/5] Instalacja Elektryk SEP G1 wewnątrz kontenera ${CTID}..."
UPDATE_FLAG="--auto-update"
if [ "$ENABLE_AUTO_UPDATE" != "true" ]; then
    UPDATE_FLAG="--no-auto-update"
fi

pct exec "$CTID" -- env DEBIAN_FRONTEND=noninteractive bash -c "
    set -euo pipefail
    apt-get update -qq
    apt-get install -y -qq --no-install-recommends git curl ca-certificates
    if [ -d '${APP_DIR}/.git' ]; then
        git -c safe.directory='${APP_DIR}' -C '${APP_DIR}' fetch origin '${BRANCH}'
        git -c safe.directory='${APP_DIR}' -C '${APP_DIR}' checkout '${BRANCH}'
        git -c safe.directory='${APP_DIR}' -C '${APP_DIR}' pull --ff-only origin '${BRANCH}'
    else
        git clone --branch '${BRANCH}' '${REPO_URL}' '${APP_DIR}'
    fi
    bash '${APP_DIR}/deploy/proxmox-lxc/install.sh' '${UPDATE_FLAG}'
"

CT_FINAL_IP="$(pct exec "$CTID" -- hostname -I 2>/dev/null | awk '{print $1}' || true)"
if [ -z "$CT_FINAL_IP" ]; then
    CT_FINAL_IP="<IP-KONTENERA>"
fi

echo ""
echo "========================================================================"
echo "  ✅ Kontener Proxmox LXC (CTID: ${CTID}) gotowy!"
echo "========================================================================"
echo "  🌐 Adres aplikacji:     http://${CT_FINAL_IP}:8080"
echo "  📖 Dokumentacja API:    http://${CT_FINAL_IP}:8080/docs"
echo "  🚪 Wejście do konsoli:  pct enter ${CTID}"
echo "  🔄 Aktualizacja ręczna: wpisz 'update' wewnątrz konsoli CT ${CTID}"
echo "========================================================================"
