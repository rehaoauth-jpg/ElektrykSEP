# ⚡ SEP G1 (Elektryka 2026) – Platforma Szkoleniowo-Egzaminacyjna E/D

[![Python 3.12](https://img.shields.io/badge/Python-3.12-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111+-009688.svg)](https://fastapi.tiangolo.com/)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED.svg)](https://www.docker.com/)
[![TailwindCSS](https://img.shields.io/badge/Tailwind-CSS%203.x-38B2AC.svg)](https://tailwindcss.com/)
[![SEP 2026](https://img.shields.io/badge/Standard-SEP%20G1%202026-orange.svg)](#zakres-merytoryczny-2026)
[![GitHub](https://img.shields.io/badge/GitHub-ElektrykSEP-181717.svg?logo=github)](https://github.com/rehaoauth-jpg/ElektrykSEP)

Nowoczesna, interaktywna aplikacja webowa przygotowująca kandydatów do państwowych egzaminów kwalifikacyjnych **Grupy 1 (Urządzenia, instalacje i sieci elektroenergetyczne)** w kategoriach **Eksploatacja (E)** oraz **Dozór (D)**. Opracowana w oparciu o aktualny stan prawny i normy techniczne obowiązujące w Polsce na rok **2026** (m.in. PN-HD 60364-4-41, PN-HD 60364-6, PN-HD 60364-7-722:2019-01, PN-EN 50110-1:2024-04, PN-EN 60445:2018-01, PN-EN IEC 50522, wytyczne ERC 2021/2025 oraz Rozporządzenie ME z 28.08.2019 r. t.j. Dz.U. 2021 poz. 1210).

📦 **Repozytorium GitHub:** [https://github.com/rehaoauth-jpg/ElektrykSEP](https://github.com/rehaoauth-jpg/ElektrykSEP)

---

## 🆕 Historia zmian

### v1.5.0 (2027-01-01)

**Bezpieczeństwo**
- `update.sh`: po nieudanej aktualizacji przywracana jest poprzednia wersja (lokalne zmiany na serwerze nie są nadpisywane), a kolejne uruchomienie ponawia próbę.
- Treść żądania jest odczytywana dopiero po autoryzacji i ma limit rozmiaru; parametr `search` ma limit 100 znaków; plik bazy ma uprawnienia 0600.
- Zależności są instalowane z weryfikacją hashy (`--require-hashes`). Usunięto zalecenie ufania całemu zakresowi `172.16.0.0/12`.
- Egzamin i demo nie wysyłają do przeglądarki poprawnych odpowiedzi, ocenia je serwer.
- Sesja trwa domyślnie 24 h, dodano wylogowanie ze wszystkich urządzeń.
- Ciasteczka `Secure` domyślnie poza `localhost`, HSTS przy HTTPS.
- Identyfikator egzaminu nadaje serwer; egzamin można zakończyć tylko raz, czas liczy serwer.

**Zmiany zachowania, o których warto wiedzieć**
- Przez zwykłe `http` pod adresem innym niż `localhost` logowanie nie jest utrzymywane.
- Egzaminu nie da się rozpocząć offline. Egzaminy trwające w chwili wdrożenia zostaną odrzucone.
- Tryby nauki, baza wiedzy i przegląd nadal pokazują odpowiedzi zalogowanym. `/api/demo/check` pozwala anonimowo sprawdzać odpowiedzi (limit 30/min).

**Pytania**
- Poprawiono pytania: 2, 5, 7, 8, 10, 46, 54, 62, 64, 67, 69, 72, 80, 81, 82.
- Dodano pytania 85–104 i dwa działy: „Przepisy i kwalifikacje” oraz „Eksploatacja urządzeń”. Źródła: `data/question_sources.md`.

**Do weryfikacji przez osobę z uprawnieniami (niezmienione lub słabiej potwierdzone)**
- Pytania 21, 34, 36, 38, 44, 47, 50, 51, 55, 57, 58, 59, 65, 68, 70, 71, 73, 75, 76, 77, 84.
- Większości numerów punktów norm PN nie dało się sprawdzić (normy płatne).
- Wartości w części pozostałych pytań (m.in. 1, 3, 4, 6, 11, 12) nie były sprawdzane u źródła.
- Pytania 85–87 i 92–104 opierają się na źródłach wtórnych (portale, producenci, standardy wykonawcy).
- W wielu starszych pytaniach (68 z pierwszych 84) poprawna odpowiedź jest najdłuższa, co ułatwia zgadywanie.

**Nie zrobiono**
- Obraz bazowy Dockera nie ma przypiętego skrótu (digest).
- `update.sh` nie był testowany na działającym systemd ani w kontenerze LXC.

---

## 🚀 Szybki Start (Quickstart)

Aplikację można uruchomić natychmiast na kilka sposobów: **skryptem 1-kliknięciowym**, w **kontenerze Docker** albo jako dedykowany **kontener LXC na Proxmoxie** z bezpieczną aktualizacją i backupem SQLite z repozytorium [ElektrykSEP](https://github.com/rehaoauth-jpg/ElektrykSEP).

### Sposób 1: Skrypty 1-Kliknięciowe (Natywne uruchomienie bez Dockera – Najszybsze!)

Projekt zawiera gotowe skrypty startowe, które automatycznie wykrywają zainstalowanego Pythona (w tym Python 3.11/3.12 w standardowych lokalizacjach Windows/Linux), tworzą środowisko wirtualne `.venv`, instalują zależności z `requirements.txt` i uruchamiają serwer.

#### Windows (PowerShell / CMD / Eksplorator):
Wystarczy dwukrotnie kliknąć plik **[`run_app.bat`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/run_app.bat)** lub wpisać w konsoli:
```cmd
run_app.bat
```

#### Linux / macOS / WSL:
```bash
chmod +x run_app.sh
./run_app.sh
```

Po uruchomieniu aplikacja otwiera się pod adresem: **[http://localhost:8080](http://localhost:8080)**  
*(Dokumentacja OpenAPI/Swagger `/docs` jest domyślnie wyłączona — `ENABLE_DOCS=false`; do lokalnego podglądu deweloperskiego ustaw `ENABLE_DOCS=true`.)*

---

### Sposób 2: Docker Compose (Zalecany dla środowisk kontenerowych)

Wymagany zainstalowany [Docker Desktop](https://www.docker.com/products/docker-desktop/) lub Docker Engine.

```bash
# 1. Sklonuj / wejdź do katalogu projektu
cd "Aplikacja do egzaminu Elektryka"

# 2. Skopiuj szablon konfiguracji (opcjonalne dla logowania Google/Gmail)
cp .env.example .env

# 3. Zbuduj i uruchom kontener w tle
docker compose up -d --build

# 4. Sprawdź stan kontenera (healthcheck)
docker compose ps
```

Otwórz w przeglądarce: **[http://localhost:8080](http://localhost:8080)**

Aby zatrzymać aplikację:
```bash
docker compose down
```

---

### Sposób 3: Docker CLI

```bash
# Budowa obrazu wieloetapowego
docker build -t sep-exam-app:latest .

# Przygotowanie katalogu danych dla UID 10001 (appuser) na hoście Linux
mkdir -p data && sudo chown -R 10001:10001 data

# Uruchomienie kontenera z wiązaniem wyłącznie do localhost i trwałym wolumenem danych
docker run -d --name sep_exam_app -p 127.0.0.1:8080:8080 -v ./data:/app/data sep-exam-app:latest

# Podgląd logów
docker logs -f sep_exam_app
```

---

### Sposób 4: Ręczne Uruchomienie Lokalne (Python 3.11+)

```bash
# 1. Utworzenie i aktywacja wirtualnego środowiska
python -m venv .venv

# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

# 2. Instalacja zależności produkcyjnych
pip install --require-hashes -r requirements.txt

# (Opcjonalnie dla developerów / testów)
pip install --require-hashes -r requirements-dev.txt

# 3. Uruchomienie serwera aplikacji (produkcja lokalna)
uvicorn backend.main:app --host 127.0.0.1 --port 8080

# Tryb developerski (automatyczny reload przy zmianach w kodzie):
uvicorn backend.main:app --host 127.0.0.1 --port 8080 --reload
```

Aplikacja będzie dostępna pod adresem: **http://localhost:8080**  
*(Dokumentacja OpenAPI/Swagger pod `/docs` jest domyślnie wyłączona ze względów bezpieczeństwa; w trybie deweloperskim możesz ją włączyć ustawiając `ENABLE_DOCS=true`.)*

---

### Sposób 5: Kontener LXC na Proxmox (bezpieczna aktualizacja z GitHuba)

Rozwiązanie idealne do stałego hostowania w sieci domowej / firmowej na **Proxmox VE**. Aplikacja działa jako usługa `systemd` pod nieuprzywilejowanym użytkownikiem systemowym `elektryk` z prawem zapisu ograniczonym wyłącznie do katalogu `data/`, podczas gdy kod aplikacji, `.git/`, `.venv/` oraz `deploy/` pozostają własnością `root:root`. Aktualizacje wykonuje się **ręcznie jako `root`** z repozytorium (`https://github.com/rehaoauth-jpg/ElektrykSEP`).

#### Opcja 5A: Tworzenie kontenera bezpośrednio z głównego terminala hosta Proxmox (jak Proxmox Community Scripts)

Uruchom poniższe polecenie w **głównym terminalu (Shell) hosta Proxmox VE** jako `root` — skrypt [`deploy/proxmox-lxc/ct-elektryk-sep.sh`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/deploy/proxmox-lxc/ct-elektryk-sep.sh) automatycznie wykryje wolny `CTID`, storage (`rootdir` i `vztmpl`), mostek `vmbr*`, pobierze szablon Debian 12, utworzy nieuprzywilejowany kontener LXC i zainstaluje aplikację:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/rehaoauth-jpg/ElektrykSEP/main/deploy/proxmox-lxc/ct-elektryk-sep.sh)"
```

**Tryb bezobsługowy (wszystkie ustawienia automatyczne, bez pytań):**
```bash
curl -fsSL https://raw.githubusercontent.com/rehaoauth-jpg/ElektrykSEP/main/deploy/proxmox-lxc/ct-elektryk-sep.sh | bash -s -- --default
```
*(Opcjonalnie możesz nadpisać parametry przez zmienne środowiskowe, np. `CTID=120 CT_IP=192.168.1.50/24 CT_GATEWAY=192.168.1.1`).*

#### Opcja 5B: Instalacja w istniejącym kontenerze LXC

##### Zalecane parametry kontenera LXC:
- **System operacyjny**: Debian 12 (Bookworm) lub Ubuntu 22.04 / 24.04 LTS
- **Typ kontenera**: Unprivileged LXC (nieuprzywilejowany) z włączoną funkcją **`--features nesting=1`** (*Options → Features → Nesting* w GUI Proxmox lub `pct set <CTID> -features nesting=1` na hoście Proxmox — **wymagane**, ponieważ izolacja `systemd` w `elektryk-sep.service` korzysta z `ProtectSystem=strict`, `PrivateTmp=true` i `PrivateDevices=true`)
- **Zasoby**: `1 vCPU`, `512 MB RAM` (lub `1 GB` z zapasem), `4 GB` przestrzeni dyskowej, sieć z DHCP / statycznym IP

##### Instalacja jednym poleceniem (wewnątrz istniejącego kontenera LXC jako `root`):

```bash
apt-get update && apt-get install -y git && git clone https://github.com/rehaoauth-jpg/ElektrykSEP.git /opt/elektryk-sep && bash /opt/elektryk-sep/deploy/proxmox-lxc/install.sh
```

Skrypt [`deploy/proxmox-lxc/install.sh`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/deploy/proxmox-lxc/install.sh) automatycznie:
1. Instaluje `git`, `python3`, `python3-venv`, `python3-pip`, `curl`, `sqlite3` i `ca-certificates`.
2. Tworzy użytkownika systemowego `elektryk` (bez powłoki logowania).
3. Konfiguruje środowisko `.venv` i instaluje produkcyjne zależności z `requirements.txt`.
4. Ustawia ścisłe uprawnienia: `/opt/elektryk-sep`, `.git/`, `.venv/`, `deploy/` oraz `data/questions.json` należą do `root:root` (`0755`/`0644`), a użytkownik `elektryk` ma prawo zapisu wyłącznie w `/opt/elektryk-sep/data` (bez `data/backups/`, które należy do `root:root` z prawami `0700`).
5. Rejestruje i uruchamia izolowaną usługę `elektryk-sep.service` (systemd sandboxing: `ProtectSystem=strict`, `ReadWritePaths=/opt/elektryk-sep/data`, `NoNewPrivileges=true`, `CapabilityBoundingSet=`) nasłuchującą domyślnie na `127.0.0.1:8080` (`BIND_HOST=127.0.0.1`, `--proxy-headers --forwarded-allow-ips 127.0.0.1`; konfiguracja nadpisywana w `/opt/elektryk-sep/.env`) oraz tworzy polecenie `update` / `elektryk-update`.
6. Pozostawia timer automatycznych aktualizacji `elektryk-sep-update.timer` **domyślnie wyłączony** (i wyłącza ewentualne starsze jednostki automatyczne).
7. Wyświetla podsumowanie instalacji (w tym domyślny bind `127.0.0.1:8080` dla reverse proxy / tunelu oraz wyłączone `/docs`).

#### Jak działa aktualizacja ręczna (Zero Downtime + Backup SQLite):
- Ze względów bezpieczeństwa automatyczny timer [`elektryk-sep-update.timer`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/deploy/proxmox-lxc/elektryk-sep-update.timer) **nie jest instalowany ani włączany domyślnie** (unikamy cyklicznego wykonywania niezweryfikowanego `git pull` + `pip install` jako `root`).
- Ręczne uruchomienie [`deploy/proxmox-lxc/update.sh`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/deploy/proxmox-lxc/update.sh) (poleceniem `update` lub `elektryk-update` jako `root`):
  1. Weryfikuje, że `/opt/elektryk-sep`, `.git/`, `deploy/`, `update.sh` oraz katalogi nadrzędne należą wyłącznie do `root` i nie są zapisywalne przez grupę/innych ani nie są symlinkami (w przeciwnym razie przerywa działanie).
  2. Wykonuje `git fetch origin main` i porównuje lokalny commit `HEAD` ze zdalnym `origin/main` — **jeśli nie ma nowej wersji, kończy pracę bez restartu aplikacji (zero downtime)**.
  3. Gdy pojawi się nowa wersja: tworzy bezpieczny backup bazy postępów `sqlite3 ... ".backup ..."` do `data/backups/progress-YYYYMMDD-HHMMSS.db` (`0600 root:root`, retencja maks. **5** kopii), pobiera zmiany (`git pull --ff-only origin main`), aktualizuje `.venv` przy zmianie `requirements.txt` (wraz z `pip check`), przywraca ścisłe uprawnienia (`root:root` na kodzie, `elektryk` wyłącznie w `data/`), restartuje `elektryk-sep.service` i sprawdza `/api/health`.

> [!WARNING]
> **Opcjonalna auto-aktualizacja (`elektryk-sep-update.timer`):** Jednostki `elektryk-sep-update.service` oraz `elektryk-sep-update.timer` w repozytorium są **opcjonalne i domyślnie wyłączone**. Włączenie ich wymaga jawnej ręcznej instalacji w `/etc/systemd/system/` przez administratora `root` i jest zalecane wyłącznie wtedy, gdy w pełni ufasz repozytorium źródłowemu oraz weryfikujesz podpisy commitów/tagów.

#### Przydatne polecenia administracyjne w LXC:
Po instalacji w konsoli kontenera wystarczy wpisać jako `root` polecenie **`update`** (lub **`elektryk-update`**), aby ręcznie i bezpiecznie zaktualizować aplikację z GitHuba.

```bash
# Ręczne sprawdzenie i instalacja aktualizacji jako root (wystarczy samo 'update'):
update
# (alternatywnie: elektryk-update lub /opt/elektryk-sep/deploy/proxmox-lxc/update.sh)

# Podgląd statusu aplikacji:
systemctl status elektryk-sep.service
journalctl -u elektryk-sep.service -n 50
```

---

## 🔐 Logowanie przez Google (Gmail) i Publikacja na mikr.us (Docker)

Aplikacja wspiera bezpieczne logowanie kontem **Google / Gmail (OAuth 2.0 Authorization Code + PKCE S256)** z pełną izolacją postępów w bazie SQLite (`data/progress.db`) dla każdego użytkownika osobno. Domyślnie serwer wymusza uwierzytelnianie (`AUTH_REQUIRED=true`, fail-closed): bez zalogowania użytkownik może korzystać z **Trybu Demo** na stronie startowej, natomiast endpointy `/api/session*` zwracają `401` (lokalny tryb gościa `"default"` wymaga jawnego `AUTH_REQUIRED=false`). Przy pustym `ALLOWED_EMAILS` domyślnie obowiązuje `ALLOW_ALL_GOOGLE_ACCOUNTS=true` (każde zweryfikowane konto Google może się zalogować, dopóki nie ograniczysz dostępu przez `ALLOWED_EMAILS` lub nie ustawisz `ALLOW_ALL_GOOGLE_ACCOUNTS=false`).

### Krok 1: Konfiguracja w Google Cloud Console

1. Wejdź na **[Google Cloud Console](https://console.cloud.google.com/)** i zaloguj się swoim kontem Google.
2. W górnym pasku utwórz nowy projekt (np. `Elektryk-SEP-2026`) i wybierz go.
3. W menu bocznym przejdź do **APIs & Services → OAuth consent screen** (Ekran zgody OAuth):
   - Wybierz typ **External** (Zewnętrzny) i kliknij **Create**.
   - Podaj nazwę aplikacji (np. `Elektryk SEP G1 2026`), adres e-mail pomocy oraz e-mail dewelopera, następnie zapisz kolejne kroki.
   - W zakładce **Audience / Test users** dodaj swoje adresy Gmail (jeśli aplikacja pozostaje w trybie *Testing*), lub opublikuj ją jako *In production*, aby mogły logować się dowolne konta z listy `ALLOWED_EMAILS`.
4. Przejdź do **APIs & Services → Credentials → + CREATE CREDENTIALS → OAuth client ID**:
   - **Application type**: `Web application`
   - **Name**: `Elektryk SEP Docker`
   - **Authorized JavaScript origins** (opcjonalnie):
     - `https://twoja-domena.pl`
     - `http://localhost:8080`
   - **Authorized redirect URIs** *(KLUCZOWE — wpisz dokładny adres callback)*:
     - Dla domeny produkcyjnej na mikr.us: `https://twoja-domena.pl/api/auth/google/callback`
     - Dla testów lokalnych: `http://localhost:8080/api/auth/google/callback`
5. Skopiuj wygenerowane **Client ID** oraz **Client secret** — będą potrzebne w pliku `.env`.

### Krok 2: Wdrożenie jako kontener Docker na serwerze mikr.us

1. Zaloguj się przez SSH na swój VPS **mikr.us**, sklonuj repozytorium i utwórz plik `.env` na podstawie [`.env.example`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/.env.example):

```bash
git clone https://github.com/rehaoauth-jpg/ElektrykSEP.git
cd ElektrykSEP
cp .env.example .env
nano .env
```

2. Wypełnij zmienne w `.env`:

```dotenv
GOOGLE_CLIENT_ID=twoj-client-id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=twoj-client-secret

# Zalecany jawny URL aplikacji za reverse proxy (wylicza callback <APP_BASE_URL>/api/auth/google/callback
# oraz wymusza flagę Secure na ciasteczkach bez ufania surowym nagłówkom X-Forwarded-*):
APP_BASE_URL=https://twoja-domena.pl
# Alternatywnie pełny callback URL:
GOOGLE_REDIRECT_URI=https://twoja-domena.pl/api/auth/google/callback

# Wygeneruj losowy sekret (lub zostaw puste — serwer sam zapisze go w data/.session_secret):
SESSION_SECRET=wklej-dlugi-losowy-ciag-znakow

# Ograniczenie dostępu TYLKO do wybranych adresów Gmail (gdy puste, domyślnie ALLOW_ALL_GOOGLE_ACCOUNTS=true wpuszcza zweryfikowane konta Google):
ALLOWED_EMAILS=twoj.email@gmail.com,kolega@gmail.com
# Ustaw false, aby zablokować logowanie gdy ALLOWED_EMAILS jest puste:
ALLOW_ALL_GOOGLE_ACCOUNTS=true

# Adres(y) email administratorów z dostępem do Panelu Administratora (statystyki + zarządzanie kontami):
ADMIN_EMAILS=twoj.email@gmail.com
```

> [!TIP]
> Domyślnie przy pustym `ALLOWED_EMAILS` ustawienie `ALLOW_ALL_GOOGLE_ACCOUNTS=true` pozwala logować się każdemu zweryfikowanemu kontu Google (z pełną izolacją danych per użytkownik). Jeśli chcesz wpuścić **tylko siebie lub wybrane konta**, ustaw `ALLOWED_EMAILS=jan.kowalski@gmail.com,anna.nowak@gmail.com` (wtedy każde inne konto jest blokowane błędem `email_not_allowed`, nawet przy `ALLOW_ALL_GOOGLE_ACCOUNTS=true`) albo ustaw `ALLOW_ALL_GOOGLE_ACCOUNTS=false`. Konta wpisane w `ADMIN_EMAILS` mają zawsze dostęp i widzą przycisk **Panel Admina** (ikona tarczy). W kontenerach Proxmox LXC konfigurację umieść w `/opt/elektryk-sep/.env` (`chmod 600`, właściciel `root:root`) — unit `elektryk-sep.service` wczytuje ją przez `EnvironmentFile=-/opt/elektryk-sep/.env`.

##### Tabela zmiennych środowiskowych (`.env`)

| Zmienna | Domyślna wartość | Opis |
| :--- | :--- | :--- |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | *(puste)* | Dane klienta OAuth 2.0 z Google Cloud Console (wymagane do logowania Google). |
| `APP_BASE_URL` | *(puste)* | Jawny bazowy URL aplikacji za reverse proxy (np. `https://twoja-domena.pl`); automatycznie wylicza callback i wymusza `Secure` cookies bez ufania `X-Forwarded-*`. |
| `GOOGLE_REDIRECT_URI` | *(puste)* | Opcjonalny pełny adres callback OAuth2 (ma priorytet przed `APP_BASE_URL`). |
| `AUTH_REQUIRED` | `true` | Wymusza uwierzytelnianie (fail-closed — bez sesji endpointy `/api/questions*`, `/api/categories`, `/api/exam`, `/api/session*` zwracają `401`). Ustaw `false` wyłącznie dla lokalnego trybu jednego użytkownika. |
| `ALLOWED_EMAILS` | *(puste)* | Lista dozwolonych adresów email (po przecinku). Gdy niepusta, wpuszcza wyłącznie wskazane konta (oraz `ADMIN_EMAILS`). |
| `ALLOW_ALL_GOOGLE_ACCOUNTS` | `true` | Gdy `ALLOWED_EMAILS` jest puste: `true` wpuszcza każde zweryfikowane konto Google; `false` blokuje logowanie kont spoza `ADMIN_EMAILS`. |
| `ADMIN_EMAILS` | *(puste)* | Lista adresów email administratorów z dostępem do `/api/admin/*` i Panelu Admina. |
| `SESSION_SECRET` | *(puste)* | Sekret HMAC-SHA256 do podpisywania ciasteczek sesyjnych (min. 32 znaki w produkcji). |
| `SESSION_SECRET_FILE` | *(obok `PROGRESS_DB_PATH`)* | Opcjonalna ścieżka do automatycznie generowanego pliku `.session_secret` (`0600`). |
| `REQUIRE_SESSION_SECRET` | `false` | Gdy `true`, serwer wymaga jawnego `SESSION_SECRET` ($\ge 32$ znaki) przy starcie i nie tworzy pliku `.session_secret` (zalecane przy wielu instancjach). |
| `SESSION_TTL_SECONDS` | `86400` | Czas ważności sesji użytkownika w sekundach (domyślnie `86400` = 24 godziny). Wylogowanie wszystkich urządzeń: `POST /api/auth/logout-all`. |
| `RATE_LIMIT_ENABLED` | `true` | Włącza sliding-window rate limiting na wrażliwych endpointach (`/api/auth/*`, `/api/session*`, `/api/admin/*`). |
| `ENABLE_DOCS` | `false` | Domyślnie wyłącza endpointy OpenAPI (`/docs`, `/redoc`, `/openapi.json` zwracają `404`). Ustaw `true` wyłącznie do lokalnego dev/debugu. |
| `TRUST_PROXY_HEADERS` | `false` | Gdy `true`, backend ufa `X-Forwarded-Proto` / `X-Forwarded-Host` / `X-Forwarded-For` wyłącznie od adresów z `TRUSTED_PROXY_IPS` (wymaga też `TRUSTED_HOSTS`). |
| `TRUSTED_PROXY_IPS` | `127.0.0.1,::1` | Lista zaufanych IP reverse proxy (np. `127.0.0.1,::1,172.17.0.1` dla proxy na hoście za mostkiem Dockera). Wpisuj dokładne adresy IP, nie całe podsieci. |
| `TRUSTED_HOSTS` | *(puste)* | Lista dozwolonych nagłówków `Host` (wymagana przy `TRUST_PROXY_HEADERS=true`). |
| `FORCE_HTTPS_COOKIES` | `false` | Wymusza flagę `Secure` na ciasteczkach sesyjnych niezależnie od wykrytego schematu. Domyślnie flaga `Secure` jest **włączona** dla każdego hosta poza `localhost`, `127.0.0.1` i `[::1]`. Uwaga: dostęp przez zwykły `http://` pod adresem innym niż localhost **nie będzie już utrzymywał logowania** (przeglądarka odrzuci ciasteczka `Secure`); używaj HTTPS. Nagłówek `Strict-Transport-Security` (`max-age=31536000`, bez `includeSubDomains`) wysyłany jest tylko przy żądaniach HTTPS, nigdy dla localhost. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Zaufane IP/CIDR przekazywane do Uvicorn `--forwarded-allow-ips` (nigdy `*`; przy Docker bridge dodaj dokładny IP bramy mostka, bez podsieci). |
| `BIND_HOST` | `127.0.0.1` | Adres nasłuchu mapowanego portu w `docker-compose.yml`, LXC (`elektryk-sep.service`) oraz skryptach `run_app.*`. |
| `ALLOWED_ORIGINS` | *(puste)* | Opcjonalna lista dozwolonych originów CORS (domyślnie aplikacja działa same-origin). |

3. Uruchom kontener z mapowaniem portu `8080` i wolumenem `./data:/app/data`:

```bash
# Na Linuxie upewnij się, że katalog ./data należy do UID 10001 (appuser):
mkdir -p data && sudo chown -R 10001:10001 data

# Budowa i start kontenera
docker compose up -d --build
docker compose ps
```

4. **Konfiguracja HTTPS (Reverse Proxy na mikr.us)**:
   Google OAuth wymaga połączenia **HTTPS** dla domen publicznych (poza `localhost`). Domyślnie `docker-compose.yml` mapuje port na `127.0.0.1:8080` (`BIND_HOST=127.0.0.1`), kontener ogranicza `--forwarded-allow-ips` do `127.0.0.1` (`FORWARDED_ALLOW_IPS`), a backend ignoruje nagłówki `X-Forwarded-*` (`TRUST_PROXY_HEADERS=false`). Ustaw `APP_BASE_URL=https://twoja-domena.pl` (lub `GOOGLE_REDIRECT_URI`) w `.env`, aby bezpiecznie wymusić `https://` i `Secure` cookies bez polegania na nagłówkach `X-Forwarded-*`.

   > [!IMPORTANT]
   > **Docker bridge a `TRUSTED_PROXY_IPS` / `FORWARDED_ALLOW_IPS`:** Gdy reverse proxy (Caddy/Nginx) działa bezpośrednio na hoście Linux i łączy się z portem `127.0.0.1:8080` kontenera Docker przez sieć bridge (zwykle brama sieci, np. `172.17.0.1` dla domyślnej sieci `bridge`), wewnątrz kontenera adres źródłowy połączenia to brama mostka Dockera, **a nie `127.0.0.1`**. Jeśli włączasz `TRUST_PROXY_HEADERS=true` (lub chcesz, aby Uvicorn `--proxy-headers` i rate limiter odczytywały prawdziwe IP klienta z `X-Forwarded-For`), dopisz **dokładny adres IP** bramy mostka Dockera (nie podsieć) do **obu** zmiennych w `.env`. Sprawdź bramę poleceniem `docker network inspect <nazwa_sieci>` (pole `IPAM.Config` → `Gateway`; dla domyślnej sieci użyj `docker network inspect bridge`), np.:
   > ```dotenv
   > TRUST_PROXY_HEADERS=true
   > TRUSTED_PROXY_IPS=127.0.0.1,::1,172.17.0.1
   > FORWARDED_ALLOW_IPS=127.0.0.1,172.17.0.1
   > TRUSTED_HOSTS=twoja-domena.pl
   > ```
   > Nigdy nie używaj `*` w `FORWARDED_ALLOW_IPS` ani `TRUSTED_PROXY_IPS`. Nie wpisuj też całych podsieci ani szerokich zakresów prywatnych: każdy taki wpis ufa wszystkim hostom i kontenerom w tym zakresie.

   - **Wariant A — Caddy** *(najprostszy, automatyczny certyfikat SSL Let's Encrypt)* w `/etc/caddy/Caddyfile`:
     ```caddy
     twoja-domena.pl {
         reverse_proxy 127.0.0.1:8080
     }
     ```
   - **Wariant B — Nginx** *(z Certbot / SSL)*:
     ```nginx
     server {
         listen 443 ssl http2;
         server_name twoja-domena.pl;

         location / {
             proxy_pass http://127.0.0.1:8080;
             proxy_set_header Host $host;
             proxy_set_header X-Real-IP $remote_addr;
             proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
             proxy_set_header X-Forwarded-Proto $scheme;
             proxy_set_header X-Forwarded-Host $host;
         }
     }
     ```
   - **Wariant C — Subdomena mikr.us / Cloudflare Tunnel (`cloudflared`)**: przekieruj tunel bezpośrednio na `http://localhost:8080` (nagłówki `X-Forwarded-Proto: https` są przekazywane automatycznie).

---

## 🏗️ Architektura Systemu

Aplikacja została zaprojektowana w architekturze modułowej, łączącej asynchroniczny backend w Pythonie (FastAPI + SQLite) z lekkim interfejsem Single Page Application (SPA). Cały postęp nauki, niezakończone egzaminy, historia testów, błędy oraz zakładki zapisywane są centralnie w bazie SQLite na serwerze (`data/progress.db`), dzięki czemu działają spójnie pomiędzy różnymi przeglądarkami i urządzeniami.

```
                      +---------------------------------------+
                      |       Klient (Web Browser / Mobile)   |
                      |  - HTML5, Vanilla JS, Tailwind CSS    |
                      |  - Cache awaryjny (localStorage)      |
                      +-------------------+-------------------+
                                          |
                                          | HTTP (Port 8080)
                                          v
+-----------------------------------------------------------------------------------+
|  Kontener Docker (Użytkownik nieuprzywilejowany: appuser, port: 8080)            |
|                                                                                   |
|   +---------------------------------------------------------------------------+   |
|   |                      Uvicorn ASGI Web Server                              |   |
|   +-------------------------------------+-------------------------------------+   |
|                                         |                                         |
|                                         v                                         |
|   +---------------------------------------------------------------------------+   |
|   |                        FastAPI Application                                |   |
|   |  - StaticFiles (/) -> static/index.html, static/app.js, static/style.css  |   |
|   |  - Auth API (/api/auth/*) -> Google OAuth2 + PKCE S256 + HMAC cookies     |   |
|   |  - REST API (/api/*)                                                      |   |
|   |    * Publiczne: GET /api/health, /api/demo, /api/auth/*                         |   |
|   |    * Wymagające sesji (AUTH_REQUIRED=true): /api/categories, /api/questions, /api/exam |   |
|   |    * /api/session/* (trwała sesja serwerowa izolowana per użytkownik)     |   |
|   +-------------------------------------+-------------------------------------+   |
|                                         |                                         |
|                    +--------------------+--------------------+                    |
|                    |                                         |                    |
|                    v                                         v                    |
|   +----------------------------------+   +------------------------------------+   |
|   | Baza Pytań (data/questions.json) |   | Baza Postępów SQLite (WAL)         |   |
|   |  - Pytania E, D, ALL             |   |  - data/progress.db (sesja główna) |   |
|   |  - Wyjaśnienia i normy 2026      |   |  - Wolumen Docker: ./data:/app/data|   |
|   +----------------------------------+   +------------------------------------+   |
+-----------------------------------------------------------------------------------+
```

### Stała Sesja Serwerowa i Konta Google (SQLite `data/progress.db`)

Aplikacja domyślnie wymusza **logowanie przez Google / Gmail (OAuth 2.0 + PKCE S256)** z izolowanymi sesjami per użytkownik (`session_id = "google:{sub}"`), a dla celów lokalnych po jawnym ustawieniu `AUTH_REQUIRED=false` wspiera tryb gościa (`"default"`):
- **Synchronizacja między urządzeniami i przeglądarkami**: Postęp w Trybie Nauki (wybrany zakres, kategoria, numer pytania i rozwiązane pytania), trwające egzaminy, historia ukończonych testów (ostatnie 50), rejestr błędów, zakładki oraz motyw zapisywane są w bazie SQLite [`data/progress.db`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/data/progress.db) w trybie WAL (`PROGRESS_DB_PATH`).
- **Pełna izolacja kont**: Zalogowanie na różne konta Gmail gwarantuje odseparowane statystyki, błędy, zakładki i egzaminy w tabeli `users` / `session_state`.
- **Wznawianie egzaminu**: Przerwany lub niedokończony egzamin można wznowić z innego urządzenia po zalogowaniu tym samym kontem Google dokładnie na tym samym pytaniu, z zachowanymi odpowiedziami, flagami i pozostałym czasem.
- **Trwałość w Dockerze**: Plik [`docker-compose.yml`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/docker-compose.yml) montuje katalog `./data:/app/data`, dzięki czemu zarówno baza `data/progress.db`, jak i automatycznie wygenerowany `data/.session_secret` przetrwają restarty i przebudowę kontenera. Na systemach Linux należy upewnić się, że katalog `./data` ma uprawnienia zapisu dla UID `10001` (`appuser`), np. `sudo chown -R 10001:10001 ./data`.
- **Automatyczna migracja z `localStorage`**: Jeśli baza użytkownika na serwerze jest pusta, starsze postępy zapisane wcześniej w przeglądarce (`localStorage`) są automatycznie importowane na serwer (`POST /api/session/import`).

### Struktura Katalogów i Kluczowe Pliki

- [`run_app.bat`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/run_app.bat) – 1-kliknięciowy skrypt uruchomieniowy dla systemu Windows (automatyczna instalacja `.venv` i start Uvicorn).
- [`run_app.sh`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/run_app.sh) – Skrypt startowy dla systemów Linux / macOS / WSL.
- `deploy/proxmox-lxc/` – Kompletny zestaw wdrożeniowy dla Proxmox LXC:
  - [`ct-elektryk-sep.sh`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/deploy/proxmox-lxc/ct-elektryk-sep.sh) – Skrypt dla głównego terminala hosta Proxmox VE (tworzenie nieuprzywilejowanego LXC Debian 12 + automatyczna instalacja aplikacji, tryb `whiptail` oraz `--default`).
  - [`install.sh`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/deploy/proxmox-lxc/install.sh) – Instalator LXC (Debian 12 / Ubuntu) z konfiguracją `elektryk`, `.venv`, globalnej komendy `update` i usług `systemd`.
  - [`update.sh`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/deploy/proxmox-lxc/update.sh) – Skrypt aktualizacji z GitHuba z bezpiecznym backupem `data/progress.db` do `data/backups/` i kontrolą zdrowia.
  - [`elektryk-sep.service`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/deploy/proxmox-lxc/elektryk-sep.service), [`elektryk-sep-update.service`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/deploy/proxmox-lxc/elektryk-sep-update.service), [`elektryk-sep-update.timer`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/deploy/proxmox-lxc/elektryk-sep-update.timer) – Unit usługi aplikacji oraz opcjonalne (domyślnie wyłączone) unity ręcznej/okresowej aktualizacji `systemd`.
- [`Dockerfile`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/Dockerfile) – Wieloetapowy (`multi-stage`) bezpieczny obraz bazowy `python:3.12-slim`, uruchamiany na koncie `appuser` (UID 10001).
- [`docker-compose.yml`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/docker-compose.yml) – Konfiguracja orkiestracji kontenera, mapowanie portu `8080:8080`, przekazywanie zmiennych `.env`, wolumen `./data:/app/data` oraz `healthcheck` pingujący `/api/health`.
- [`.env.example`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/.env.example) – Szablon zmiennych środowiskowych (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `APP_BASE_URL`, `SESSION_SECRET`, `REQUIRE_SESSION_SECRET`, `SESSION_SECRET_FILE`, `SESSION_TTL_SECONDS`, `RATE_LIMIT_ENABLED`, `ENABLE_DOCS`, `ALLOW_ALL_GOOGLE_ACCOUNTS`, `ALLOWED_EMAILS`, `AUTH_REQUIRED`, `TRUSTED_PROXY_IPS`, `FORWARDED_ALLOW_IPS`, `ALLOWED_ORIGINS`).
- [`.gitignore`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/.gitignore) & [`.dockerignore`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/.dockerignore) – Wykluczanie środowisk wirtualnych, `.env`, `data/.session_secret`, cache, lokalnych plików SQLite (`*.db*`) oraz `data/backups/`.
- [`data/questions.json`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/data/questions.json) – Baza **104 zbalansowanych pytań** egzaminacyjnych (`A=26, B=26, C=26, D=26`) w formacie JSON wraz z normami 2026 i objaśnieniami.
- `data/progress.db` – Plik bazy SQLite przechowujący konta Google oraz stan sesji użytkowników (tworzony automatycznie przy pierwszym uruchomieniu; backupy w `data/backups/`).
- [`backend/main.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/backend/main.py) – Główny plik serwera FastAPI, routing endpointów, ładowanie danych i serwowanie frontendu.
- [`backend/auth.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/backend/auth.py) – Moduł Google OAuth 2.0 (Authorization Code + PKCE S256), podpisywane ciasteczka HMAC-SHA256 i weryfikacja `ALLOWED_EMAILS`.
- [`backend/database.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/backend/database.py) – Warstwa persystencji SQLite (tryb WAL, bezpieczne operacje wielowątkowe z `threading.Lock()`).
- [`backend/models.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/backend/models.py) – Schematy Pydantic walidujące strukturę pytań, odpowiedzi, filtrów, egzaminów i stanu sesji.
- [`static/index.html`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/static/index.html) – Główny szablon SPA (wolny od skryptów inline oraz atrybutów `onclick=` / `oninput=`).
- [`static/app.js`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/static/app.js) oraz `static/js/` – Modułowa logika kliencka ES Modules (`utils.js`, `storage.js`, `components.js`, widoki) z delegacją zdarzeń i synchronizacją `/api/session`.
- `static/vendor/lucide.min.js` & `static/css/tailwind.css` – Lokalnie hostowane ikony Lucide (działające w pełni offline) oraz skompilowany statyczny arkusz stylów Tailwind CSS (zbudowany z `tailwind.config.js` i `tailwind.input.css` bez zewnętrznego CDN JS).
- [`static/style.css`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/static/style.css) – Dedykowane style, animacje i motywy (Light/Dark).
- [`requirements.txt`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/requirements.txt) & [`requirements-dev.txt`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/requirements-dev.txt) – Rozdzielone zależności produkcyjne (`fastapi`, `uvicorn`, `pydantic`, `httpx`) i testowe (`pytest`).
- `tests/` – Zestaw **190+ testów automatycznych** `pytest`:
  - [`tests/test_api.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/tests/test_api.py) (API, spójność i jakość bazy pytań, zasoby frontu i DevOps),
  - [`tests/test_backend_unit.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/tests/test_backend_unit.py) (testy jednostkowe backendu i nagłówków),
  - [`tests/test_full_suite.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/tests/test_full_suite.py) (pełna integracja wyszukiwania z polskimi znakami i generowania egzaminów),
  - [`tests/test_google_auth.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/tests/test_google_auth.py) (Google OAuth 2.0 + PKCE S256, `ALLOWED_EMAILS`, panel admina),
  - [`tests/test_session_persistence.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/tests/test_session_persistence.py) (trwała sesja SQLite między urządzeniami i migracja),
  - [`tests/test_security_and_best_practices.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/tests/test_security_and_best_practices.py) (CSP, CORS, CSRF, rate limiting, walidacja serwerowa, izolacja zakresu D i LXC),
  - `tests/test_etap1_*.py`, `tests/test_etap2_*.py`, `tests/test_etap3_*.py` (testy regresyjne bezpieczeństwa, UI, skryptów startowych i wdrożenia LXC).

---

## 💡 Główne Tryby i Funkcjonalności Aplikacji

Aplikacja została zaprojektowana według metodyki *Active Recall* i *Spaced Repetition*, dzieląc proces nauki na 4 zintegrowane tryby:

### 1. Tryb Nauki (Krok po kroku)
- **Filtrowanie uprawnień**: Natychmiastowy wybór zakresu (**Eksploatacja E**, **Dozór D**, lub **Wszystkie ALL**).
- **Filtrowanie kategorii**: Możliwość skupienia się na konkretnym dziale (np. *Układy sieciowe*, *Wyłączniki RCD*, *Nowoczesne instalacje 2026*).
- **Natychmiastowa weryfikacja**: Po kliknięciu odpowiedzi wariant podświetla się na zielono (odpowiedź poprawna) lub czerwono (błąd).
- **Sekcja „Wyjaśnienie i podstawa prawna”**: Akordeon rozwijający precyzyjną analizę:
  - *Dlaczego ta odpowiedź jest prawidłowa*,
  - *Dlaczego pozostałe warianty są błędne*,
  - *Dokładny numer normy lub artykuł rozporządzenia* (np. PN-HD 60364-4-41:2017, Dz.U. 2019 poz. 1830).
- **Płynna nawigacja**: Przyciski Poprzednie / Następne pytanie, wskaźnik postępu i opcja dodawania do ulubionych (zakładki).

### 2. Tryb Symulacji Egzaminu Państwowego
- **Rzeczywisty arkusz egzaminacyjny**: Algorytm generuje zbalansowany zestaw **15 pytań** ze wszystkich kategorii merytorycznych.
- **Odliczanie czasu (20 minut)**: Dynamiczny licznik imitujący presję czasową przed komisją kwalifikacyjną (SEP, SIMP, SPE, itp.).
- **Kryterium oceny**: Oficjalny próg zdawalności wynosi **80%** (minimum **12 poprawnych odpowiedzi na 15**).
- **Kompleksowy raport końcowy**:
  - Werdykt: **POZYTYWNY (ZDANY)** / **NEGATYWNY (NIEZDANY)**.
  - Wykres punktowy i procentowy.
  - Pełne zestawienie udzielonych odpowiedzi z oznaczeniem błędów i linkami do powtórek.

### 3. Centrum Powtórek (Trening Błędów)
- **Automatyczny rejestr pomyłek**: Każda błędna odpowiedź w trybie nauki lub symulacji egzaminu jest automatycznie zapisywana w sesji serwerowej SQLite (`data/progress.db`) oraz lokalnym cache przeglądarki.
- **Dedykowany trening**: Użytkownik może generować sesje powtórkowe złożone wyłącznie z pytań, które sprawiły mu trudność.
- **Usuwanie opanowanych zagadnień**: Poprawne rozwiązanie pytania w trybie powtórek pozwala usunąć je z listy błędów lub zachować do dalszej praktyki.

### 4. Baza Wiedzy i Wyszukiwarka Live
- **Wyszukiwanie pełnotekstowe**: Szybkie przeszukiwanie w czasie rzeczywistym po treści pytań, wariantach odpowiedzi, wyjaśnieniach oraz numerach norm PN-HD.
- **Szybka powtórka przed komisją**: Błyskawiczny dostęp do wzorów, czasów wyłączenia, wartości prądów zadziałania RCD i zasad postępowania powypadkowego.

---

## 📚 Zakres Merytoryczny (Wymagania 2026)

Baza [`data/questions.json`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/data/questions.json) zawiera **104 zbalansowane pytania** (po 12 pytań w pięciu kategoriach, 17 w „BHP i Pierwsza Pomoc”, 14 w „Wyłączniki RCD”, 9 w „Eksploatacja urządzeń” i 4 w „Przepisy i kwalifikacje”; równomierny rozkład poprawnych odpowiedzi: **`A=26, B=26, C=26, D=26`**), opracowane według stanu prawnego i norm technicznych na rok **2026** (m.in. `PN-EN 50110-1:2024-04`, `PN-EN 60445:2018-01`, `PN-EN IEC 50522`, `PN-HD 60364-7-722:2019-01`, wytyczne `ERC 2021/2025`, `t.j. Dz.U. 2021 poz. 1210`):

1. **BHP i Pierwsza Pomoc**:
   - Rozporządzenie Ministra Energii z dnia 28 sierpnia 2019 r. w sprawie BHP przy urządzeniach energetycznych (`t.j. Dz.U. 2021 poz. 1210`) oraz `PN-EN 50110-1:2024-04`.
   - Prace pod napięciem (PPN), prace w pobliżu napięcia i w stanie beznapięciowym.
   - 5 złotych zasad bezpieczeństwa elektrycznego (odłączenie, zabezpieczenie przed ponownym załączeniem, sprawdzenie braku napięcia, uziemienie i zwarcie, osłonięcie strefy prac).
   - Resuscytacja krążeniowo-oddechowa (RKO 30:2) i użycie defibrylatora AED wg aktualnych wytycznych **ERC 2021/2025**.
2. **Układy sieciowe niskiego napięcia (nn)**:
   - Charakterystyka i różnice układów TN-C, TN-S, TN-C-S, TT oraz IT; oznaczenia przewodów wg **PN-EN 60445:2018-01** (`PN-EN IEC 60445`).
   - Warunki rozdzielenia przewodu PEN na PE i N oraz punkt uziemienia rozdziału.
3. **Ochrona przeciwporażeniowa (PN-HD 60364-4-41)**:
   - Ochrona podstawowa (przed dotykiem bezpośrednim) i ochrona przy uszkodzeniu (przed dotykiem pośrednim).
   - Warunek samoczynnego wyłączenia zasilania (SWZ): $Z_s \times I_a \le U_0$.
   - Dopuszczalne maksymalne czasy wyłączenia zasilania dla układów TN i TT przy napięciu 230V AC (0,4 s dla TN, 0,2 s dla TT w obwodach odbiorczych $\le 32\text{ A}$).
4. **Wyłączniki różnicowoprądowe (RCD)**:
   - Klasyfikacja i zastosowanie: Typ AC (wycofywany w nowych projektach), Typ A (prądy stałe pulsujące), Typ F i B (falowniki, ładowarki EV).
   - Czułość $I_{\Delta n} = 30\text{ mA}$ jako uzupełnienie ochrony podstawowej.
   - Badanie i czasy zadziałania wyłączników krótkozwłocznych i selektywnych.
5. **Pomiary ochronne i odbiorcze (PN-HD 60364-6)**:
   - Pomiary impedancji pętli zwarcia i dobór mierników.
   - Pomiary rezystancji izolacji (napięcia probiercze 250V / 500V / 1000V, minimalne rezystancje $1\text{ M}\Omega$).
   - Sprawdzanie ciągłości przewodów ochronnych i wyrównawczych prądem min. 200 mA.
6. **Specyfika dla Dozoru (D)**:
   - Organizacja prac: polecenia pisemne, ustne, bez polecenia.
   - Role w zespole: Poleceniodawca, Koordynujący, Dopuszczający, Kierujący zespołem, Nadzorujący.
   - Opracowywanie i aktualizacja Instrukcji Ruchu i Eksploatacji.
   - Odpowiedzialność prawna i karna za stan techniczny urządzeń.
7. **Nowoczesne instalacje 2026**:
   - **Instalacje fotowoltaiczne (PV)**: Zabezpieczenia po stronie DC (SPD Typu 1/2), rozłączniki izolacyjne, ryzyko łuku elektrycznego.
   - **Magazyny energii (BESS)**: Wentylacja, ochrona przed rozbiegiem termicznym (thermal runaway), odłączniki przeciwpożarowe.
   - **Stacje ładowania pojazdów elektrycznych (EV)** wg **PN-HD 60364-7-722**: Wykrywanie prądów upływu DC $\ge 6\text{ mA}$ (RDC-DD lub RCD Typu B).
   - **Przeciwpożarowy Wyłącznik Prądu (PWP)**: Zasady lokalizacji, sterowania i odbioru technicznego.
8. **Eksploatacja urządzeń** (9 pytań):
   - Stopnie ochrony IP i dobór gniazd oraz urządzeń w strefach łazienki.
   - Ograniczniki przepięć (SPD) typów 1, 2 i 3: miejsce montażu oraz zalecana długość przewodów przyłączeniowych.
   - Stopień ochrony IP sprzętu na placu budowy oraz przełączanie obiektu między agregatem a siecią operatora.
9. **Przepisy i kwalifikacje** (4 pytania):
   - Zatrudnianie osób bez świadectwa kwalifikacyjnego przy samodzielnej eksploatacji urządzeń energetycznych.
   - Formy sprawdzania kwalifikacji przez komisje oraz wystawianie świadectw kwalifikacyjnych.
   - Dokumenty określające terminy przeglądów, prób i pomiarów (§ 4 ust. 1 pkt 6 rozporządzenia o BHP).

---

## 📝 Instrukcja Rozszerzania Bazy Pytań (`data/questions.json`)

Baza pytań znajduje się w pliku [`data/questions.json`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/data/questions.json). Jest to plik w standardowym formacie JSON, w pełni walidowany przy starcie serwera FastAPI.

### Struktura Schematu JSON

Każde pytanie w tablicy głównej musi spełniać poniższy schemat:

```json
{
  "id": "unikalny_identyfikator_tekstowy",
  "category": "Dokładna nazwa kategorii",
  "scope": "E | D | ALL",
  "question": "Treść pytania egzaminacyjnego...",
  "options": [
    { "id": "A", "text": "Pierwszy wariant odpowiedzi" },
    { "id": "B", "text": "Drugi wariant odpowiedzi" },
    { "id": "C", "text": "Trzeci wariant odpowiedzi" },
    { "id": "D", "text": "Czwarty wariant odpowiedzi" }
  ],
  "correct_option_id": "A",
  "explanation": {
    "simple_explanation": "Krótkie i zwięzłe wyjaśnienie, dlaczego odpowiedź jest poprawna.",
    "why_others_wrong": "Uzasadnienie, dlaczego pozostałe warianty są błędne lub nieadekwatne.",
    "legal_norm": "Oznaczenie normy technicznej lub artykułu rozporządzenia (np. PN-HD 60364-4-41:2017)."
  }
}
```

### Opis Pól

| Pole | Typ | Wymagane | Dopuszczalne wartości / Opis |
| :--- | :--- | :---: | :--- |
| `id` | `string` | **TAK** | Unikalny identyfikator, np. `"ev-001"`, `"rcd-014"`, `"d-bhp-005"`. |
| `category` | `string` | **TAK** | Jedna z 9 kategorii merytorycznych (dokładna pisownia). |
| `scope` | `string` | **TAK** | `"E"` (Eksploatacja), `"D"` (Dozór) lub `"ALL"` (wspólne dla obu uprawnień). |
| `question` | `string` | **TAK** | Jasno i precyzyjnie sformułowane pytanie w języku polskim. |
| `options` | `array` | **TAK** | Dokładnie 4 obiekty wariantów odpowiedzi z identyfikatorami `"A"`, `"B"`, `"C"`, `"D"`. |
| `correct_option_id` | `string` | **TAK** | Klucz poprawnej odpowiedzi: `"A"`, `"B"`, `"C"` lub `"D"`. |
| `explanation.simple_explanation` | `string` | **TAK** | Merytoryczne objaśnienie techniczne. |
| `explanation.why_others_wrong` | `string` | **TAK** | Wskazanie błędów w pozostałych wariantach. |
| `explanation.legal_norm` | `string` | **TAK** | Numer normy PN / PN-HD / PN-EN lub akt prawny (Dz.U.). |

### Kompletny Przykład Nowego Pytania

```json
{
  "id": "ev_pwp_2026_01",
  "category": "Nowoczesne instalacje 2026 (PV, BESS, EV, PWP)",
  "scope": "ALL",
  "question": "Jakie wymaganie dotyczące zabezpieczenia różnicowoprądowego stawia norma PN-HD 60364-7-722 dla punktu ładowania pojazdów elektrycznych (EV)?",
  "options": [
    {
      "id": "A",
      "text": "Dopuszczalne jest stosowanie wyłącznie standardowego wyłącznika RCD typu AC o czułości 100 mA."
    },
    {
      "id": "B",
      "text": "Każdy punkt ładowania musi być chroniony przez wyłącznik RCD typu B lub wyłącznik typu A w połączeniu z urządzeniem RDC-DD wykrywającym prąd stały gładki >= 6 mA."
    },
    {
      "id": "C",
      "text": "Nie wymaga się stosowania wyłączników różnicowoprądowych, o ile zastosowano uziemienie fundamentowe."
    },
    {
      "id": "D",
      "text": "Wymagany jest wyłącznik selektywny RCD o prądzie zadziałania 500 mA."
    }
  ],
  "correct_option_id": "B",
  "explanation": {
    "simple_explanation": "W ładowarkach EV baterie trakcyjne DC mogą wygenerować składową stałą prądu upływu, która nasyca rdzeń tradycyjnego RCD typu AC/A (efekt zaślepienia). Wymagany jest RCD Typu B lub Typ A wraz z modułem RDC-DD (6 mA DC).",
    "why_others_wrong": "Typ AC (A) nie zabezpiecza przed prądem stałym i ulega nasyceniu; brak RCD (C) jest niedopuszczalny w instalacjach zasilania pojazdów; RCD 500 mA (D) nie spełnia warunku uzupełniającej ochrony przeciwporażeniowej.",
    "legal_norm": "PN-HD 60364-7-722:2019-01 pkt 722.531.2.101"
  }
}
```

### Krok po kroku: Dodawanie i Walidacja Nowego Pytania

1. Otwórz plik [`data/questions.json`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/data/questions.json) w edytorze kodu (pamiętając o zachowaniu zrównoważonego rozkładu liter `A`, `B`, `C`, `D` w `correct_option_id`).
2. Dodaj nowy obiekt pytania na końcu tablicy (pamiętając o przecinku po poprzednim obiekcie).
3. Przeprowadź szybką weryfikację składni JSON w konsoli:
   ```bash
   python -m json.tool data/questions.json > /dev/null
   ```
   *(Na systemie Windows PowerShell)*:
   ```powershell
   Get-Content -Raw data\questions.json | ConvertFrom-Json | Out-Null
   ```
4. Uruchom testy automatyczne, które automatycznie sprawdzą unikalność identyfikatorów i poprawność schematów:
   ```bash
   pytest tests/test_api.py -v
   ```

---

## 📡 Dokumentacja Endpointów REST API

Aplikacja udostępnia przejrzysty interfejs programistyczny REST:

| Metoda | Ścieżka | Parametry Query | Opis |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/health` | — | Sprawdzenie stanu backendu (`healthcheck`). Zwraca `{ "status": "ok", "question_count": N }` (publiczny). |
| `GET` | `/api/categories` | — | Lista wszystkich kategorii pytań wraz z liczbą pytań (wymaga sesji gdy `AUTH_REQUIRED=true`, HTTP `401` bez zalogowania). |
| `GET` | `/api/questions` | `scope` (opcjonalny: `E`, `D`, `ALL`), `category` (opcjonalny), `search` (opcjonalny) | Lista pytań przefiltrowana wg zadanych kryteriów (wymaga sesji gdy `AUTH_REQUIRED=true`, HTTP `401` bez zalogowania). |
| `GET` | `/api/demo` | `count` (opcjonalny: `3`–`8`, domyślnie `5`) | Zestaw przykładowych pytań do trybu demo na stronie startowej (publiczny, bez zapisywania progresu). |
| `POST` | `/api/demo/check` | — | Sprawdzenie odpowiedzi w trybie demo: serwer zwraca poprawną odpowiedź i wyjaśnienie (publiczny, limit 30 żądań/min). |
| `GET` | `/api/questions/{id}` | — | Pobranie pojedynczego pytania po unikalnym identyfikatorze `id` (wymaga sesji gdy `AUTH_REQUIRED=true`, HTTP `401` bez zalogowania). |
| `GET` | `/api/exam` | `scope` (opcjonalny: `E`, `D`, `ALL`, domyślnie `ALL`) | Losowy, zbalansowany arkusz 15 pytań z podziałem na kategorie. Serwer zapisuje wydany egzamin (`examId`, zakres, identyfikatory pytań, czas startu) — tylko takie egzaminy są przyjmowane przez `PUT /api/session/active-exam` i `POST /api/session/exams/complete` (wymaga sesji gdy `AUTH_REQUIRED=true`, HTTP `401` bez zalogowania). |
| `GET` | `/api/session` | — | Pobranie pełnego stanu sesji zalogowanego użytkownika (lub domyślnej w trybie lokalnym; HTTP `401` gdy `AUTH_REQUIRED=true` bez sesji). |
| `PUT` / `POST` / `DELETE` | `/api/session/*` | — | Zapisywanie postępu nauki, aktywnego egzaminu, historii testów, błędów, zakładek, motywu oraz migracja danych z `localStorage`. Aktywny egzamin przyjmowany tylko dla `examId` wydanego przez serwer: czas startu i limit (20 min) ustawia serwer. `POST /api/session/exams/complete` kończy egzamin dokładnie raz (ponowne zakończenie: `409`, nieznany egzamin: `403`), a czas liczy od startu po stronie serwera (maks. 20 min; wartości czasu z klienta są ignorowane). Powtórzona identyczna odpowiedź w Trybie Nauki na to samo pytanie w ciągu 60 s nie zwiększa statystyk. Import (`/api/session/import`) nie przenosi aktywnego egzaminu. |
| `GET` | `/api/auth/me` | — | Status uwierzytelnienia (`authenticated`, `auth_required`, `google_enabled`, dane `user` lub `null`). |
| `GET` | `/api/auth/google/login` | — | Rozpoczęcie logowania Google OAuth 2.0 + PKCE S256 (przekierowanie `302` do `accounts.google.com`, lub `503` bez kluczy). |
| `GET` | `/api/auth/google/callback` | `code`, `state` | Weryfikacja PKCE i `state`, sprawdzenie `ALLOWED_EMAILS`, zapis użytkownika w SQLite i ustawienie ciasteczka `elektryk_session`. |
| `POST` | `/api/auth/logout` | — | Wylogowanie i wyczyszczenie ciasteczka sesji `elektryk_session`. |
| `POST` | `/api/auth/logout-all` | CSRF | Unieważnia wszystkie sesje zalogowanego użytkownika (wszystkie urządzenia) i czyści ciasteczka na bieżącym urządzeniu. |
| `GET` | `/api/admin/users` | — | Statystyki zalogowanych użytkowników i ich postępy (wymaga konta z `ADMIN_EMAILS`, HTTP `401`/`403`). |
| `POST` | `/api/admin/users/{user_id}/reset` | — | Wyzerowanie postępów nauki/egzaminów wybranego użytkownika przez administratora. |
| `DELETE` | `/api/admin/users/{user_id}` | — | Trwałe usunięcie użytkownika Google wraz z jego sesją SQLite (`progress.db`). |

Dokumentacja OpenAPI/Swagger (`/docs`, `/redoc`, `/openapi.json`) jest **domyślnie wyłączona** ze względów bezpieczeństwa (`ENABLE_DOCS=false`, zwraca `404`). W środowisku deweloperskim można ją włączyć przez ustawienie `ENABLE_DOCS=true`.

---

## 🧪 Testowanie i Jakość Kodu

W projekcie zaimplementowano pełen zestaw testów jednostkowych i integracyjnych przy użyciu biblioteki `pytest` i `httpx`. Aby uruchomić testy, zainstaluj zależności developerskie z pliku [`requirements-dev.txt`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/requirements-dev.txt):

```bash
# Instalacja zależności developerskich i testowych
pip install --require-hashes -r requirements-dev.txt

# Uruchomienie wszystkich testów
pytest -v

# Uruchomienie wybranego zestawu testów
pytest tests/test_api.py -v --tb=short
```

Zakres weryfikowany przez testy:
- Poprawność składniowa i unikalność identyfikatorów w [`data/questions.json`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/data/questions.json).
- Poprawność generowania arkusza egzaminacyjnego (dokładnie 15 pytań, poprawna reprezentacja kategorii).
- Prawidłowe działanie filtrów uprawnień (`scope=E`, `scope=D`).
- Serwowanie zasobów statycznych (SPA) na ścieżce głównej `/`.
- Dostępność i poprawność odpowiedzi endpointu `/api/health`.

---

## 🔒 Bezpieczeństwo i Dobra Praktyka Konteneryzacji

1. **Użytkownik nieuprzywilejowany (`non-root`)**: Kontener tworzy dedykowaną grupę i użytkownika `appuser` (UID 10001, GID 10001) bez uprawnień roota w systemie hosta (`USER appuser`).
2. **Minimalizacja powierzchni ataku i gotowe pakiety**: Zastosowano `python:3.12-slim` oraz wieloetapowe budowanie (`multi-stage build`) z samymi zależnościami produkcyjnymi (`requirements.txt`), bez narzędzi kompilacyjnych w obrazie końcowym. `docker-compose.yml` wiąże domyślnie `127.0.0.1:8080`, Uvicorn ogranicza `--forwarded-allow-ips` do `127.0.0.1` (`FORWARDED_ALLOW_IPS`), a aplikacja ignoruje niezaufane nagłówki `X-Forwarded-*` bez jawnej konfiguracji (`APP_BASE_URL` / `TRUST_PROXY_HEADERS` + `TRUSTED_HOSTS`).
3. **Ścisła polityka CSP i brak inline JS/CSS**: Aplikacja wymusza nagłówki `Content-Security-Policy` (`script-src 'self'` bez zewnętrznych skryptów CDN ani `'unsafe-inline'`, `style-src` bez `'unsafe-inline'`, z `img-src` rozszerzonym o `https://lh3.googleusercontent.com` dla awatarów Google), `Permissions-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` oraz `Referrer-Policy`. Wszystkie zdarzenia UI obsługiwane są poprzez delegację zdarzeń (`data-action`), bez atrybutów `onclick=`, `style=` ani skryptów inline.
4. **Lokalne zasoby i praca offline**: Biblioteka ikon Lucide (`static/vendor/lucide.min.js`) oraz skompilowany plik stylów Tailwind CSS (`static/css/tailwind.css`) są hostowane lokalnie w kontenerze, co eliminuje zewnętrzne zależności JS CDN i umożliwia pełne działanie stylów oraz ikon bez dostępu do sieci zewnętrznej.
5. **Walidacja po stronie serwera i bezpieczny CORS**: Serwer weryfikuje poprawność odpowiedzi w Trybie Nauki i na egzaminie na podstawie bazy `data/questions.json` (ignorując próby sfałszowania wyniku po stronie klienta), ogranicza rozmiar payloadów (np. limit 256 KB dla `/api/session/active-exam`) oraz domyślnie blokuje obcy CORS (opcjonalna konfiguracja przez zmienną środowiskową `ALLOWED_ORIGINS`).
6. **Wbudowany Healthcheck**: Instrukcja `HEALTHCHECK` w `Dockerfile` i `docker-compose.yml` regularnie odpytuje endpoint `/api/health`, zapewniając automatyczne wykrywanie awarii przez orkiestratory (Docker Compose, Kubernetes).
7. **Trwałość danych między urządzeniami**: Stała sesja serwerowa zapisuje postęp w lokalnej bazie SQLite (`data/progress.db`, domyślnie montowanej przez wolumen `./data:/app/data`), bez przesyłania danych do usług zewnętrznych. `localStorage` pełni rolę lokalnego cache awaryjnego.

---

## 📄 Licencja

Projekt udostępniany na licencji open-source (MIT). Materiały merytoryczne i pytania opracowane na podstawie ogólnodostępnych polskich norm państwowych PN-HD oraz Rozporządzeń Ministra Energii i Klimatu.
