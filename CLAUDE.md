# Garmin Plan Loader – pamięć projektu dla Claude

Jeden projekt do wszystkiego, co dotyczy Garmina: strona www do wgrywania planów od trenera
oraz **connector MCP**, przez który Claude w czacie claude.ai sam wysyła plany i czyta dane.
Wcześniejszy projekt FIT_ANALYZER (analiza FIT + czat) jest przenoszony tutaj i ma zostać zarchiwizowany.

## Architektura

| Plik | Rola |
|---|---|
| `web.py` | Flask: strona, API `/api/*` (logowanie, MFA, podgląd, wysyłka), rejestruje MCP |
| `mcp_serwer.py` | Serwer MCP `POST /mcp` (Streamable HTTP, bezstanowy, odpowiedzi JSON), narzędzia, autoryzacja |
| `garmin_dane.py` | Odczyt danych z Garmina → zwięzłe, defensywne podsumowania (brak pola = None, nie błąd) |
| `dysk_google.py` | FIT na Dysku Google (OAuth, zakres `drive`; lista folderu, upload multipart, bez dublowania po numerze aktywności; nic nie kasuje) |
| `garmin_io.py` | Logowanie (hasło/MFA/token) i idempotentna wysyłka planów + kalendarz |
| `plan.py` | Format planu (JSON po polsku) → JSON treningu Garmin, podgląd, prompt dla AI |
| `ustawienia.py` | Strefy tętna (S1–S5), mocy (P1–P5), FTP |
| `cwiczenia.py` | Katalog ćwiczeń siłowych Garmin: aliasy (`ALIASY`) → dokładna nazwa po normalizacji → nazwa techniczna → sama kategoria; bez dopasowania częściowego (podobne nazwy tylko jako podpowiedź) |
| `zepp.py` | Zepp Life (nieoficjalne API): logowanie kontem Xiaomi, odświeżanie app_token z login_token, rekordy wagi |
| `waga.py` | Łącznik wagi: `POST /waga/<tryb>` (wołane z `.github/workflows/waga.yml`), filtry, deduplikacja, Garmin + arkusz „Pomiary/Waga”, stan i backup zaszyfrowane na Dysku, narzędzie MCP `waga` |
| `static/` | Frontend (bez zewnętrznych skryptów, CSP `self`) |
| `tests/` | unittest/pytest na atrapach Garmina (bez sieci) |

Cały dostęp do Garmina idzie **jedną nieoficjalną biblioteką `garminconnect`** (zapis i odczyt).
Świadoma decyzja: oficjalne Garmin Personal API jest tylko do odczytu, a zapis i tak wymaga
ścieżki nieoficjalnej – jedna biblioteka = jeden token, więcej danych (Training Readiness/Status).

## Narzędzia MCP

`format_planu`, `moje_ustawienia`, `sprawdz_plan`, `wyslij_plan`, `kalendarz`, `usun_z_kalendarza`,
`plan_treningu`, `aktywnosci`, `trening`, `serie`, `plan_vs_wykonanie`, `pobierz_fit` (Dysk Google albo
podpisane linki `/fit/<token>`, 1 h), `polacz_dysk_google` (link → `/google/polacz/<token>` → Google →
`/google/powrot` pokazuje zaszyfrowany `GOOGLE_TOKEN` do wpisania w Render), `stan_dysku` (duplikaty, braki
vs Garmin, `uzupelnij`), `wellness` (do 92 dni, `pola`), `gotowosc`, `strumienie`, `sklad_ciala`,
`historia_metryk`, `sprzet`, `rekordy`, `prognozy`, `stare_treningi`, `usun_treningi` (sprzątanie biblioteki, po potwierdzeniu), `waga` (łącznik wagi, w `waga.py`), `surowe_dane` (diagnostyka, lista źródeł w `ZRODLA_SUROWE`). Zasada: plan najpierw `sprawdz_plan` → podgląd →
akceptacja użytkownika → `wyslij_plan`. Błędy narzędzi zwracamy jako `isError` z polskim komunikatem.
Nowe narzędzie = wpis w słowniku `NARZEDZIA` w `mcp_serwer.py` + test w `tests/test_mcp.py`.

## Konfiguracja i wdrożenie

- Hosting: **Render, plan free**, serwis `garmin-plan-loader`
  (`srv-dc1c1aetlv9c73bmggm0`), adres `https://garmin-plan-loader.onrender.com`, gałąź `main`.
- **Auto-deploy po pushu nie zadziałał** (stan na 2026-11-22) – po pushu do `main` uruchom wdrożenie
  przez API: `POST https://api.render.com/v1/services/srv-dc1c1aetlv9c73bmggm0/deploys`.
  Logi: `GET /v1/logs?ownerId=<owner>&resource=srv-dc1c1aetlv9c73bmggm0`.
- Zmienne środowiskowe (wartości tylko w Render, nigdy w repo – repo jest publiczne):
  - `SECRET_KEY` – szyfruje tokeny; zmiana unieważnia `GARMIN_TOKEN`,
  - `MCP_TOKEN` – hasło connectora; claude.ai wysyła `Authorization: Bearer <MCP_TOKEN>`,
  - `GARMIN_TOKEN` – zaszyfrowany token Garmina (strona → „Connector dla Claude”),
  - `USTAWIENIA` – opcjonalnie strefy/FTP (JSON w formacie `ustawienia.py`),
  - `KOD_DOSTEPU` – opcjonalny kod do strony,
  - `GARMIN_WLASCICIEL` – profileId konta Garmin właściciela (logowanie na stronie zapisuje token dla connectora),
  - `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_TOKEN`, `DYSK_FOLDER_ID` / `DYSK_FOLDER`, `DYSK_ZAKRES` –
    Dysk Google dla FIT. Folder docelowy właściciela: „Obsidian Vault/Dane treningowe/FIT (surowe pliki z Garmina)”
    (ID w `DYSK_FOLDER_ID` na Render); pliki tam mają nazwy `<activity_id>.zip`.
- Connector w claude.ai: URL `.../mcp`, **Authentication: „No sign-in”** + nagłówek `Authorization`.
  claude.ai domyślnie proponuje OAuth („Sign in now”), bo `/mcp` bez tokenu zwraca 401 – trzeba to zmienić.
- Środowisko Claude Code ma dopuszczony host `garmin-plan-loader.onrender.com` (od 2026-11-23): narzędzia
  można wywołać wprost `POST /mcp` z nagłówkiem `Authorization: Bearer <MCP_TOKEN>` (token zna właściciel;
  nie zapisywać go w repo). Lista narzędzi `mcp__Garmin__*` w sesji odświeża się dopiero po ponownym połączeniu.
- Zweryfikowane endpointy (2026-11-23, żywe API): `/activity-service/activity/{id}/exerciseSets` (ciężar w gramach,
  `startTime` w UTC, `wktStepIndex` w numeracji FIT - krok powtórzenia po dzieciach), `/workout-service/workout/{id}`
  (`weightValue` w kg, patrz niżej), `/download-service/files/activity/{id}` (zip z `<id>_ACTIVITY.fit`).
  P2: pogoda `/weather` w °F i mph; RPE `directWorkoutRpe` 10–100, `directWorkoutFeel` 0–100 (tylko w szczegółach
  aktywności, nie w liście); prędkość progu mleczanowego w (m/s)/10; `get_weekly_training_status` zwraca wpisy
  dzienne; `get_training_readiness_range` ma kilka wpisów na dzień (brany `AFTER_WAKEUP_RESET`); VO2max „generic”
  bywa kopią rowerowego (sport CYCLING) - pomijany dla biegu.

## Trening siłowy (specyfikacja 2026-12-11)

- Zegarek rozpoznaje ćwiczenie po parze (`category`, `exerciseName`). Dwa kroki z tą samą kategorią i pustą nazwą
  i różnym ciężarem/powtórzeniami = błąd w `sprawdz_plan` (hipoteza z 01.12/04.12, do potwierdzenia testem na zegarku).
- Ćwiczenie na czas: domyślnie krok przygotowania (rest + lap.button) przed każdą serią; `przerwa`/`przygotowanie`
  przyjmują czas, „przycisk” albo „brak”; `skipLastRestStep`, gdy dalej jest przygotowanie. Ciężar kroku na czas
  także w `description`. Listy w `powtorzenia`/`ciezar`/`czas` rozwijają serie na pojedyncze kroki.
- `wyslij_plan` po wysyłce czyta trening z Connect i porównuje krok po kroku (`odczyt_kontrolny`).
- `weightValue` w treningu wysyłamy w **kilogramach** (`weightUnit` kilogram, `factor` 1000 to tylko metadane).
  Gramy (12500) dawały w Garmin Connect i na zegarku tysiące kg i brak podpowiedzi ciężaru (sprawdzone na zegarku
  2026-12-11). Tak samo buduje biblioteka `garminconnect` 0.3.2x. Treningi wysłane 25.11-11.12 mają gramy -
  `garmin_dane._kg` rozróżnia po wielkości (> 400 = gramy). Ciężar w seriach aktywności (`exerciseSets`) jest w gramach.
- `serie`/`plan_vs_wykonanie`: serie < 5 s = `podejrzana` (podwójne kliknięcie), poza tonażem; `uwaga_trening`, gdy
  aktywność zrobiono z treningu spoza kalendarza tego dnia.

## Znane ryzyka

- **Rotacja refresh tokenu Garmina** (potwierdzona 2026-11-24: po wielu restartach `GARMIN_TOKEN` z Render był
  już unieważniony). Rozwiązanie: najnowszy token trzymany zaszyfrowany na Dysku Google właściciela
  (`.garmin-plan-loader-token.json` w katalogu głównym, `mcp_serwer.PLIK_TOKENU`). Kolejność wczytywania: Dysk →
  `GARMIN_TOKEN`. Po każdym wywołaniu, jeśli biblioteka odświeżyła token, zapis na Dysk. Logowanie na stronie
  zapisuje token dla connectora **tylko** dla konta `GARMIN_WLASCICIEL` (profileId z socialProfile) - strona jest
  publiczna, obce konta nie mogą podmienić konta connectora.
- Darmowy Render usypia serwer po ~15 min; pierwsze wywołanie może przekroczyć czas.
- Odpowiedzi Garmina są nieudokumentowane – pola w `garmin_dane.py` mogą wymagać poprawek;
  `trening` z `surowe=true` zwraca pełną odpowiedź do diagnozy.
- Limity zapytań Garmina (429) – stąd limity zakresów: aktywności 92 dni, wellness 14 dni.
- **Łącznik wagi / Zepp**: synchronizacja może wylogować Zepp Life na telefonie (wg SmartScaleConnect) - dlatego
  hasło tylko raz (tryb `test`), potem odświeżanie tokenu; nigdy nie wołać wylogowania. Endpointy Zepp w `zepp.py`
  są z kodu referencyjnego - do potwierdzenia na żywym API (`docs/wykonanie-waga.md`). Publiczne repo: odpowiedzi
  `/waga/*` i podsumowania workflow bez masy/składu ciała (pełne dane tylko w MCP `waga`).

## Plan prac

- [x] Etap 1: connector MCP (plany + odczyt danych), wdrożony i sprawdzony na prawdziwym koncie (2026-11-22).
- [x] Specyfikacja 2026-11-23, P1: `serie`, `plan_treningu`, `plan_vs_wykonanie`, `pobierz_fit` (wdrożone, testy akceptacyjne OK).
- [x] `ingest_fit.py` (repo FIT_ANALYZER, prywatne): tabele `sets`, `lengths`, `workout_steps`, `--uzupelnij`,
      `progi_zmierzone` + widok `sessions_progi` (2026-11-23).
- [x] Dysk Google dla `pobierz_fit`: połączony i sprawdzony 2026-11-23 (aplikacja OAuth opublikowana, „In production”).
- [x] Specyfikacja 2026-11-23, P2 (2026-11-23): rozszerzony `trening`, `strumienie`, `sklad_ciala`, `historia_metryk`,
      `wellness` do 92 dni. Zweryfikowane na żywym API (bieg 24559234030, basen 25124549994, rok historii).
- [x] Specyfikacja 2026-11-23, P3 (2026-11-23): `sprzet`, `rekordy` (mapowanie typeId w `TYPY_REKORDOW`), `prognozy`.
- [x] Łącznik wagi Xiaomi/Zepp -> Garmin + arkusz (2026-11-26, kod i testy; kroki 0-4 wg `docs/wykonanie-waga.md`).
- [ ] Etap 2: `analiza_treningu` z pliku FIT (NP, TSS, IF, decoupling, krzywa mocy – kod w
      FIT_ANALYZER `ingest_fit.py`) i `obciazenie` (CTL/ATL/TSB).
- [ ] Etap 3: README, archiwizacja repo FIT_ANALYZER (robi właściciel w ustawieniach GitHub).

## Konwencje

- Kod, komunikaty i nazwy po polsku (bez polskich znaków w identyfikatorach).
- Testy: `python -m pytest -q tests` (CI: `.github/workflows/testy.yml`, Python 3.12).
- Nie dodawać zależności bez potrzeby; MCP jest napisany ręcznie we Flasku (bez SDK), zgodność
  sprawdzona oficjalnym klientem `mcp`.
