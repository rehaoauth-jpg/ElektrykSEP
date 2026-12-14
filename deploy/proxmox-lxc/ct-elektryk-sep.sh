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
  CT_VLAN, CT_STORAGE, CT_TEMPLATE_STORAGE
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
if [ "${ENABLE_AUTO_UPDATE:-false}" = "true" ]; then
    echo "[OSTRZEŻENIE] ENABLE_AUTO_UPDATE jest ignorowane — automatyczne aktualizacje są wyłączone ze względów bezpieczeństwa." >&2
fi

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
}

run_text_wizard() {
    local tty_fd=0
    if (: </dev/tty) 2>/dev/null; then
        exec {tty_fd}</dev/tty
    fi

    echo "========================================================================"
    echo "  Elektryk SEP G1 (2026) - Tworzenie kontenera Proxmox LXC"
    echo "========================================================================"
    echo "  Wykryte ustawienia domyślne:"
    echo "    CTID: ${CTID} | Hostname: ${CT_HOSTNAME} | CPU: ${CT_CORES} | RAM: ${CT_RAM}MB | Dysk: ${CT_DISK}GB"
    echo "    Storage: ${CT_STORAGE} | Szablony: ${CT_TEMPLATE_STORAGE} | Bridge: ${CT_BRIDGE} | IP: ${CT_IP}"
    echo ""
    local use_def=""
    read -r -p "Użyć domyślnych ustawień? [T/n]: " use_def <&"$tty_fd" || use_def="${use_def:-T}"
    if [[ "$use_def" =~ ^[nN]$ ]]; then
        local ans=""
        ans=""; read -r -p "CTID [${CTID}]: " ans <&"$tty_fd" || true; CTID="${ans:-$CTID}"
        ans=""; read -r -p "Hostname [${CT_HOSTNAME}]: " ans <&"$tty_fd" || true; CT_HOSTNAME="${ans:-$CT_HOSTNAME}"
        ans=""; read -r -p "CPU Cores [${CT_CORES}]: " ans <&"$tty_fd" || true; CT_CORES="${ans:-$CT_CORES}"
        ans=""; read -r -p "RAM (MB) [${CT_RAM}]: " ans <&"$tty_fd" || true; CT_RAM="${ans:-$CT_RAM}"
        ans=""; read -r -p "Dysk (GB) [${CT_DISK}]: " ans <&"$tty_fd" || true; CT_DISK="${ans:-$CT_DISK}"
        ans=""; read -r -p "Storage rootdir [${CT_STORAGE}]: " ans <&"$tty_fd" || true; CT_STORAGE="${ans:-$CT_STORAGE}"
        ans=""; read -r -p "Storage vztmpl [${CT_TEMPLATE_STORAGE}]: " ans <&"$tty_fd" || true; CT_TEMPLATE_STORAGE="${ans:-$CT_TEMPLATE_STORAGE}"
        ans=""; read -r -p "Bridge [${CT_BRIDGE}]: " ans <&"$tty_fd" || true; CT_BRIDGE="${ans:-$CT_BRIDGE}"
        ans=""; read -r -p "IP ('dhcp' lub CIDR np. 192.168.1.50/24) [${CT_IP}]: " ans <&"$tty_fd" || true; CT_IP="${ans:-$CT_IP}"
        if [ "$CT_IP" != "dhcp" ]; then
            ans=""; read -r -p "Gateway [${CT_GATEWAY}]: " ans <&"$tty_fd" || true; CT_GATEWAY="${ans:-$CT_GATEWAY}"
        fi
        ans=""; read -r -p "VLAN Tag (opcjonalnie) [${CT_VLAN}]: " ans <&"$tty_fd" || true; CT_VLAN="${ans:-$CT_VLAN}"
    fi

    if [ "$tty_fd" -ne 0 ]; then
        exec {tty_fd}<&-
    fi
}

if [ "$USE_DEFAULTS" != "true" ] && { [ -t 0 ] || (: </dev/tty) 2>/dev/null; }; then
    if command -v whiptail >/dev/null 2>&1 && (: </dev/tty) 2>/dev/null; then
        run_whiptail_wizard
    else
        run_text_wizard
    fi
fi

# 5. Walidacja wykrytych/podanych parametrów
if [[ ! "$CTID" =~ ^[0-9]+$ ]] || [ "$CTID" -lt 100 ] || [ "$CTID" -gt 999999999 ]; then
    echo "[BŁĄD] Nieprawidłowy identyfikator CTID: '${CTID}' (wymagana liczba 100..999999999)." >&2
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

if [[ ! "$BRANCH" =~ ^[a-zA-Z0-9_./-]+$ ]] || [[ "$BRANCH" == -* ]]; then
    echo "[BŁĄD] Nieprawidłowa nazwa gałęzi BRANCH: '${BRANCH}'." >&2
    exit 1
fi

if [[ ! "$REPO_URL" =~ ^https://[a-zA-Z0-9._/:@-]+$ ]]; then
    echo "[BŁĄD] Nieprawidłowy adres repozytorium REPO_URL (wymagane https://): '${REPO_URL}'." >&2
    exit 1
fi

if [[ ! "$CT_CORES" =~ ^[0-9]+$ ]] || [[ ! "$CT_RAM" =~ ^[0-9]+$ ]] || [[ ! "$CT_DISK" =~ ^[0-9]+$ ]]; then
    echo "[BŁĄD] CT_CORES, CT_RAM oraz CT_DISK muszą być liczbami całkowitymi." >&2
    exit 1
fi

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
pct exec "$CTID" -- env DEBIAN_FRONTEND=noninteractive bash -c '
    set -euo pipefail
    target_dir="$1"
    target_branch="$2"
    target_repo="$3"
    apt-get update -qq
    apt-get install -y -qq --no-install-recommends git curl ca-certificates
    if [ -L "${target_dir}" ]; then
        echo "[BŁĄD] Bezpieczeństwo: ${target_dir} jest dowiązaniem symbolicznym." >&2
        exit 1
    fi
    if [ -d "${target_dir}/.git" ]; then
        chown root:root "${target_dir}"
        find "${target_dir}" -mindepth 1 -maxdepth 1 ! -name data -exec chown -R -h root:root {} +
        git -c safe.directory="${target_dir}" -c core.hooksPath=/dev/null -C "${target_dir}" fetch origin "${target_branch}"
        git -c safe.directory="${target_dir}" -c core.hooksPath=/dev/null -C "${target_dir}" checkout "${target_branch}"
        git -c safe.directory="${target_dir}" -c core.hooksPath=/dev/null -C "${target_dir}" pull --ff-only origin "${target_branch}"
    else
        git -c core.hooksPath=/dev/null clone --branch "${target_branch}" "${target_repo}" "${target_dir}"
    fi
    APP_DIR="${target_dir}" BRANCH="${target_branch}" REPO_URL="${target_repo}" bash "${target_dir}/deploy/proxmox-lxc/install.sh"
' _ "$APP_DIR" "$BRANCH" "$REPO_URL"

CT_FINAL_IP="$(pct exec "$CTID" -- hostname -I 2>/dev/null | awk '{print $1}' || true)"
if [ -z "$CT_FINAL_IP" ]; then
    CT_FINAL_IP="<IP-KONTENERA>"
fi

echo ""
echo "========================================================================"
echo "  ✅ Kontener Proxmox LXC (CTID: ${CTID}) gotowy!"
echo "========================================================================"
echo "  🔒 Nasłuch domyślny:   http://127.0.0.1:8080 wewnątrz CT (reverse proxy / tunel)"
echo "     Adres CT (LAN):      ${CT_FINAL_IP} (ustaw BIND_HOST=0.0.0.0 w ${APP_DIR}/.env jeśli wystawiasz bez proxy)"
echo "  📖 Dokumentacja /docs:  domyślnie wyłączona (ENABLE_DOCS=false)"
echo "  🚪 Wejście do konsoli:  pct enter ${CTID}"
echo "  🔄 Aktualizacja ręczna: wpisz 'update' wewnątrz konsoli CT ${CTID}"
echo "========================================================================"
