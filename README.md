# ⚡ SEP G1 (Elektryka 2026) – Platforma Szkoleniowo-Egzaminacyjna E/D

[![Python 3.12](https://img.shields.io/badge/Python-3.12-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111+-009688.svg)](https://fastapi.tiangolo.com/)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED.svg)](https://www.docker.com/)
[![TailwindCSS](https://img.shields.io/badge/Tailwind-CSS%203.x-38B2AC.svg)](https://tailwindcss.com/)
[![SEP 2026](https://img.shields.io/badge/Standard-SEP%20G1%202026-orange.svg)](#zakres-merytoryczny-2026)

Nowoczesna, interaktywna aplikacja webowa przygotowująca kandydatów do państwowych egzaminów kwalifikacyjnych **Grupy 1 (Urządzenia, instalacje i sieci elektroenergetyczne)** w kategoriach **Eksploatacja (E)** oraz **Dozór (D)**. Opracowana w oparciu o aktualny stan prawny i normy techniczne obowiązujące w Polsce na rok **2026** (m.in. PN-HD 60364-4-41, PN-HD 60364-6, PN-HD 60364-7-722, Rozporządzenie ME z 2019 r. w sprawie BHP przy urządzeniach energetycznych).

---

## 🚀 Szybki Start (Quickstart)

Aplikację można uruchomić natychmiast na dwa sposoby: **skryptem 1-kliknięciowym (bez Dockera)** lub za pomocą **kontenera Docker**.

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
Dokumentacja interaktywna Swagger UI: **[http://localhost:8080/docs](http://localhost:8080/docs)**

---

### Sposób 2: Docker Compose (Zalecany dla środowisk kontenerowych)

Wymagany zainstalowany [Docker Desktop](https://www.docker.com/products/docker-desktop/) lub Docker Engine.

```bash
# 1. Sklonuj / wejdź do katalogu projektu
cd "Aplikacja do egzaminu Elektryka"

# 2. Zbuduj i uruchom kontener w tle
docker compose up -d --build

# 3. Sprawdź stan kontenera (healthcheck)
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

# Uruchomienie kontenera z mapowaniem portu 8080
docker run -d --name sep_exam_app -p 8080:8080 sep-exam-app:latest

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
pip install -r requirements.txt

# (Opcjonalnie dla developerów / testów)
pip install -r requirements-dev.txt

# 3. Uruchomienie serwera aplikacji (produkcja lokalna)
uvicorn backend.main:app --host 0.0.0.0 --port 8080

# Tryb developerski (automatyczny reload przy zmianach w kodzie):
uvicorn backend.main:app --host 0.0.0.0 --port 8080 --reload
```

Aplikacja będzie dostępna pod adresem: **http://localhost:8080**  
Dokumentacja Swagger UI: **http://localhost:8080/docs**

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
|   |  - REST API (/api/*)                                                      |   |
|   |    * GET /api/health, /api/categories, /api/questions, /api/exam          |   |
|   |    * /api/session/* (trwała sesja serwerowa i synchronizacja postępów)    |   |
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

### Stała Sesja Serwerowa (SQLite `data/progress.db`)

Aplikacja korzysta z jednej współdzielonej, na stałe zalogowanej sesji serwerowej (`"default"`), bez konieczności zakładania konta ani logowania:
- **Synchronizacja między urządzeniami i przeglądarkami**: Postęp w Trybie Nauki (wybrany zakres, kategoria, numer pytania i rozwiązane pytania), trwające egzaminy, historia ukończonych testów (ostatnie 50), rejestr błędów, zakładki oraz motyw zapisywane są w bazie SQLite [`data/progress.db`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/data/progress.db) w trybie WAL (`PROGRESS_DB_PATH`).
- **Wznawianie egzaminu**: Przerwany lub niedokończony egzamin można wznowić z innego urządzenia dokładnie na tym samym pytaniu, z zachowanymi odpowiedziami, flagami i pozostałym czasem.
- **Trwałość w Dockerze**: Plik [`docker-compose.yml`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/docker-compose.yml) montuje katalog `./data:/app/data`, dzięki czemu plik `data/progress.db` przetrwa restarty i przebudowę kontenera. Na systemach Linux należy upewnić się, że katalog `./data` ma uprawnienia zapisu dla UID `10001` (`appuser`), np. `sudo chown -R 10001:10001 ./data`.
- **Automatyczna migracja z `localStorage`**: Jeśli baza na serwerze jest pusta, starsze postępy zapisane wcześniej w przeglądarce (`localStorage`) są automatycznie importowane na serwer (`POST /api/session/import`).

### Struktura Katalogów i Kluczowe Pliki

- [`run_app.bat`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/run_app.bat) – 1-kliknięciowy skrypt uruchomieniowy dla systemu Windows (automatyczna instalacja `.venv` i start Uvicorn).
- [`run_app.sh`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/run_app.sh) – Skrypt startowy dla systemów Linux / macOS / WSL.
- [`Dockerfile`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/Dockerfile) – Wieloetapowy (`multi-stage`) bezpieczny obraz bazowy `python:3.12-slim`, uruchamiany na koncie `appuser` (UID 10001).
- [`docker-compose.yml`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/docker-compose.yml) – Konfiguracja orkiestracji kontenera, mapowanie portu `8080:8080`, wolumen `./data:/app/data` oraz `healthcheck` pingujący `/api/health`.
- [`.dockerignore`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/.dockerignore) – Filtrowanie plików deweloperskich, środowisk wirtualnych i lokalnych plików bazy danych z kontekstu budowania.
- [`data/questions.json`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/data/questions.json) – Baza autorytatywnych pytań egzaminacyjnych w formacie JSON wraz z normami i objaśnieniami.
- `data/progress.db` – Plik bazy SQLite przechowujący stan stałej sesji serwerowej (tworzony automatycznie przy pierwszym uruchomieniu).
- [`backend/main.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/backend/main.py) – Główny plik serwera FastAPI, routing endpointów, ładowanie danych i serwowanie frontendu.
- [`backend/database.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/backend/database.py) – Warstwa persystencji SQLite (tryb WAL, bezpieczne operacje wielowątkowe z `threading.Lock()`).
- [`backend/models.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/backend/models.py) – Schematy Pydantic walidujące strukturę pytań, odpowiedzi, filtrów, egzaminów i stanu sesji.
- [`static/index.html`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/static/index.html) – Główny szablon SPA (wolny od skryptów inline oraz atrybutów `onclick=` / `oninput=`).
- [`static/app.js`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/static/app.js) oraz `static/js/` – Modułowa logika kliencka ES Modules (`utils.js`, `storage.js`, `components.js`, widoki) z delegacją zdarzeń i synchronizacją `/api/session`.
- `static/vendor/lucide.min.js` & `static/tailwind-config.js` – Lokalnie hostowane ikony Lucide (działające w pełni offline) oraz zewnętrzna konfiguracja Tailwind CSS zgodna ze ścisłym CSP.
- [`static/style.css`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/static/style.css) – Dedykowane style, animacje i motywy (Light/Dark).
- [`requirements.txt`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/requirements.txt) & [`requirements-dev.txt`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/requirements-dev.txt) – Rozdzielone zależności produkcyjne i developerskie/testowe (`pytest`, `httpx`).
- [`tests/test_api.py`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/tests/test_api.py) – Zestaw testów automatycznych `pytest` weryfikujący poprawność API i bazy pytań.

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

Baza pytań obejmuje 7 kluczowych działów egzaminacyjnych dla grupy G1:

1. **BHP i Pierwsza Pomoc**:
   - Rozporządzenie Ministra Energii z dnia 28 sierpnia 2019 r. w sprawie BHP przy urządzeniach energetycznych (Dz.U. 2019 poz. 1830).
   - Prace pod napięciem (PPN), prace w pobliżu napięcia i w stanie beznapięciowym.
   - 5 złotych zasad bezpieczeństwa elektrycznego (odłączenie, zabezpieczenie przed ponownym załączeniem, sprawdzenie braku napięcia, uziemienie i zwarcie, osłonięcie strefy prac).
   - Resuscytacja krążeniowo-oddechowa (RKO 30:2) i użycie defibrylatora AED.
2. **Układy sieciowe niskiego napięcia (nn)**:
   - Charakterystyka i różnice układów TN-C, TN-S, TN-C-S, TT oraz IT.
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
| `category` | `string` | **TAK** | Jedna z 7 kategorii merytorycznych (dokładna pisownia). |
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
  "category": "Nowoczesne instalacje 2026",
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
    "legal_norm": "PN-HD 60364-7-722:2019-07 punkt 722.531.2.101"
  }
}
```

### Krok po kroku: Dodawanie i Walidacja Nowego Pytania

1. Otwórz plik [`data/questions.json`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/data/questions.json) w edytorze kodu.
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
| `GET` | `/api/health` | — | Sprawdzenie stanu backendu (`healthcheck`). Zwraca `{ "status": "ok", "question_count": N }`. |
| `GET` | `/api/categories` | — | Lista wszystkich kategorii pytań wraz z liczbą pytań w każdej z nich. |
| `GET` | `/api/questions` | `scope` (opcjonalny: `E`, `D`, `ALL`), `category` (opcjonalny), `search` (opcjonalny) | Lista pytań przefiltrowana wg zadanych kryteriów. |
| `GET` | `/api/questions/{id}` | — | Pobranie pojedynczego pytania po unikalnym identyfikatorze `id`. |
| `GET` | `/api/exam` | `scope` (opcjonalny: `E`, `D`, `ALL`, domyślnie `ALL`) | Losowy, zbalansowany arkusz 15 pytań z podziałem na kategorie. |
| `GET` | `/api/session` | — | Pobranie pełnego stanu stałej sesji serwerowej (`stats`, `mistakes`, `bookmarks`, `learn_state`, `active_exam`, `exam_history`). |
| `PUT` / `POST` / `DELETE` | `/api/session/*` | — | Zapisywanie postępu nauki, aktywnego egzaminu, historii testów, błędów, zakładek, motywu oraz migracja danych z `localStorage`. |

Interaktywna dokumentacja OpenAPI/Swagger jest dostępna pod adresem:  
👉 **http://localhost:8080/docs**

---

## 🧪 Testowanie i Jakość Kodu

W projekcie zaimplementowano pełen zestaw testów jednostkowych i integracyjnych przy użyciu biblioteki `pytest` i `httpx`. Aby uruchomić testy, zainstaluj zależności developerskie z pliku [`requirements-dev.txt`](file:///c:/Users/AI/Documents/Antigravity/Aplikacja%20do%20egzaminu%20Elektryka/requirements-dev.txt):

```bash
# Instalacja zależności developerskich i testowych
pip install -r requirements-dev.txt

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
2. **Minimalizacja powierzchni ataku i gotowe pakiety**: Zastosowano `python:3.12-slim` oraz wieloetapowe budowanie (`multi-stage build`) z samymi zależnościami produkcyjnymi (`requirements.txt`), bez narzędzi kompilacyjnych w obrazie końcowym. Flaga `--proxy-headers` wspiera pracę za reverse proxy.
3. **Ścisła polityka CSP i brak inline JS**: Aplikacja wymusza nagłówki `Content-Security-Policy` (bez `'unsafe-inline'` w `script-src`), `Permissions-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` oraz `Referrer-Policy`. Wszystkie zdarzenia UI obsługiwane są poprzez delegację zdarzeń (`data-action`), bez atrybutów `onclick=` ani skryptów inline.
4. **Lokalne zasoby i praca offline**: Biblioteka ikon Lucide (`static/vendor/lucide.min.js`) jest hostowana lokalnie w kontenerze, co eliminuje zewnętrzne zależności `@latest` i umożliwia korzystanie z ikon bez dostępu do sieci zewnętrznej.
5. **Walidacja po stronie serwera i bezpieczny CORS**: Serwer weryfikuje poprawność odpowiedzi w Trybie Nauki i na egzaminie na podstawie bazy `data/questions.json` (ignorując próby sfałszowania wyniku po stronie klienta), ogranicza rozmiar payloadów (np. limit 256 KB dla `/api/session/active-exam`) oraz domyślnie blokuje obcy CORS (opcjonalna konfiguracja przez zmienną środowiskową `ALLOWED_ORIGINS`).
6. **Wbudowany Healthcheck**: Instrukcja `HEALTHCHECK` w `Dockerfile` i `docker-compose.yml` regularnie odpytuje endpoint `/api/health`, zapewniając automatyczne wykrywanie awarii przez orkiestratory (Docker Compose, Kubernetes).
7. **Trwałość danych między urządzeniami**: Stała sesja serwerowa zapisuje postęp w lokalnej bazie SQLite (`data/progress.db`, domyślnie montowanej przez wolumen `./data:/app/data`), bez przesyłania danych do usług zewnętrznych. `localStorage` pełni rolę lokalnego cache awaryjnego.

---

## 📄 Licencja

Projekt udostępniany na licencji open-source (MIT). Materiały merytoryczne i pytania opracowane na podstawie ogólnodostępnych polskich norm państwowych PN-HD oraz Rozporządzeń Ministra Energii i Klimatu.
