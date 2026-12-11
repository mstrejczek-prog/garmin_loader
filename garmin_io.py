# -*- coding: utf-8 -*-
"""
Rozmowa z Garmin Connect: logowanie (token / hasło + kod MFA) i wysyłka treningów do kalendarza.

Wersja webowa: serwer niczego nie zapisuje. Po zalogowaniu zwraca token (tekst JSON z biblioteki), który
przeglądarka trzyma u siebie (zaszyfrowany przez serwer, patrz web.py) i dołącza do kolejnych żądań.
Logowanie z MFA odbywa się w dwóch żądaniach: zaloguj_haslem() zwraca stan oczekującego logowania,
dokoncz_mfa() kończy je kodem. Hasło nie jest nigdzie zapisywane ani wypisywane.
Dostęp odbywa się przez nieoficjalną bibliotekę python-garminconnect.
"""
from __future__ import annotations

import datetime


class BladGarmin(Exception):
    """Błąd po stronie Garmin Connect - komunikat po polsku dla użytkownika."""


class TokenWygasl(BladGarmin):
    """Zapisany token jest nieważny - trzeba zalogować się ponownie."""


def _bledy_biblioteki():
    from garminconnect import (GarminConnectAuthenticationError, GarminConnectConnectionError,
                               GarminConnectTooManyRequestsError)
    return GarminConnectAuthenticationError, GarminConnectConnectionError, GarminConnectTooManyRequestsError


def _opis_bledu(e: Exception) -> str:
    try:
        auth, conn, many = _bledy_biblioteki()
    except Exception:
        return str(e)
    if isinstance(e, many):
        return "Garmin ogranicza liczbę prób (zbyt wiele żądań). Odczekaj kilkanaście minut i spróbuj ponownie."
    if isinstance(e, auth):
        return ("Nie udało się zalogować. Sprawdź e-mail, hasło i kod weryfikacyjny. "
                "Garmin potrafi też czasowo blokować logowanie spoza przeglądarki - wtedy odczekaj i spróbuj ponownie. "
                f"(szczegóły: {e})")
    if isinstance(e, conn):
        return f"Problem z połączeniem z Garmin Connect. Spróbuj ponownie za chwilę. (szczegóły: {e})"
    return str(e)


def nazwa_konta(klient) -> str:
    return (getattr(klient, "full_name", None) or getattr(klient, "display_name", None) or "konto Garmin")


def token(klient) -> str:
    """Aktualny token klienta (biblioteka odświeża go sama, więc po każdej operacji warto go odesłać)."""
    return klient.client.dumps()


def _nowy_klient(*args, **kw):
    from garminconnect import Garmin
    return Garmin(*args, **kw)


def zaloguj_tokenem(tekst_tokenu: str):
    """Klient z tokenu zapisanego w przeglądarce. Rzuca TokenWygasl, gdy token jest nieważny."""
    if not tekst_tokenu:
        raise TokenWygasl("Brak logowania - zaloguj się do Garmin Connect.")
    try:
        klient = _nowy_klient()
        klient.login(tekst_tokenu)
        return klient
    except Exception as e:
        auth, _conn, _many = _bledy_biblioteki()
        if isinstance(e, auth):
            raise TokenWygasl("Logowanie wygasło - zaloguj się ponownie.") from e
        raise BladGarmin(_opis_bledu(e)) from e


def zaloguj_haslem(email: str, haslo: str):
    """Logowanie e-mailem i hasłem.

    Zwraca ("ok", klient) albo ("mfa", stan) - stan (dane JSON) trzeba przekazać do dokoncz_mfa() razem z kodem.
    """
    if not email or not haslo:
        raise BladGarmin("Wpisz e-mail i hasło do Garmin Connect.")
    try:
        klient = _nowy_klient(email.strip(), haslo, return_on_mfa=True)
        status, stan = klient.login()
    except Exception as e:
        raise BladGarmin(_opis_bledu(e)) from e
    if status == "needs_mfa":
        return "mfa", stan
    return "ok", klient


def dokoncz_mfa(stan, kod: str):
    """Kończy logowanie wymagające kodu weryfikacyjnego (e-mail/SMS/aplikacja). Zwraca klienta."""
    kod = (kod or "").strip()
    if not kod:
        raise BladGarmin("Wpisz kod weryfikacyjny.")
    try:
        klient = _nowy_klient()
        klient.resume_login(stan, kod)
        return klient
    except Exception as e:
        raise BladGarmin(_opis_bledu(e)) from e


# ----------------------------------------------------------------- kalendarz i wysyłka

def _elementy(dane):
    if isinstance(dane, list):
        return dane
    if isinstance(dane, dict):
        for k in ("calendarItems", "workouts", "items", "scheduledWorkouts"):
            if isinstance(dane.get(k), list):
                return dane[k]
    return []


def _pasuje(it, wid, nazwa) -> bool:
    """Wpis kalendarza dotyczy treningu: po workoutId albo (awaryjnie) po nazwie."""
    if str(it.get("workoutId")) == str(wid):
        return True
    return nazwa in (it.get("title"), it.get("workoutName"), it.get("name"))


def _wszystkie_treningi(klient):
    wynik, start = [], 0
    while True:
        strona = klient.get_workouts(start, 100) or []
        wynik.extend(strona)
        if len(strona) < 100:
            return wynik
        start += 100


# ----------------------------------------------------------------- odczyt kontrolny po wysyłce

def _kroki_do_porownania(kroki, sciezka=""):
    """Drzewo kroków -> płaska lista (etykieta, pola do porównania) w kolejności stepOrder."""
    wynik = []
    for i, s in enumerate(sorted(kroki or [], key=lambda x: x.get("stepOrder") or 0), 1):
        et = f"{sciezka}{i}"
        typ = (s.get("stepType") or {}).get("stepTypeKey")
        if s.get("type") == "RepeatGroupDTO" or typ == "repeat":
            wynik.append((et, {"typ": "repeat", "serie": _liczba(s.get("numberOfIterations")),
                               "bez_ostatniej_przerwy": bool(s.get("skipLastRestStep"))}))
            wynik += _kroki_do_porownania(s.get("workoutSteps"), et + ".")
        else:
            wynik.append((et, {
                "typ": typ,
                "kategoria": s.get("category") or None,
                "cwiczenie": s.get("exerciseName") or None,
                "warunek_konca": (s.get("endCondition") or {}).get("conditionTypeKey"),
                "wartosc": _liczba(s.get("endConditionValue")),
                "ciezar": _liczba(s.get("weightValue"), dodatnia=True),
            }))
    return wynik


def _liczba(v, dodatnia=False):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if dodatnia and v <= 0:            # brak ciężaru Garmin bywa zapisywany jako 0 albo -1
            return None
        return round(float(v), 3)
    return None


def _opis_kroku(d: dict) -> str:
    if d["typ"] == "repeat":
        return f"powtórz {d['serie']:g}x"
    nazwa = "/".join(x for x in (d.get("kategoria"), d.get("cwiczenie")) if x) or d["typ"]
    return f"{nazwa} ({d['typ']})"


def porownaj_trening(plan_w: dict, connect_w: dict) -> list[str]:
    """Różnice między wysłanym treningiem a tym, co Garmin Connect ma zapisane (krok po kroku)."""
    def kroki(w):
        out = []
        for seg in (w or {}).get("workoutSegments") or []:
            out += _kroki_do_porownania(seg.get("workoutSteps"))
        return out
    a, b = kroki(plan_w), kroki(connect_w)
    roznice = []
    if len(a) != len(b):
        roznice.append(f"liczba kroków: plan {len(a)}, w Connect {len(b)}")
    nazwy_pol = {"typ": "typ kroku", "serie": "serie", "bez_ostatniej_przerwy": "pomijanie ostatniej przerwy",
                 "kategoria": "kategoria", "cwiczenie": "ćwiczenie", "warunek_konca": "warunek końca",
                 "wartosc": "wartość (powtórzenia/czas)", "ciezar": "ciężar (weightValue)"}
    for (et, p), (_, c) in zip(a, b):
        for pole, opis in nazwy_pol.items():
            if pole not in p:
                continue
            vp, vc = p.get(pole), c.get(pole)
            if pole == "bez_ostatniej_przerwy" and not vp and not vc:
                continue
            if vp != vc:
                roznice.append(f"krok {et} {_opis_kroku(p)}: {opis} - plan {vp}, w Connect {vc}")
    return roznice


def odczyt_kontrolny(klient, wid: str, w: dict) -> dict:
    """Pobiera trening z Connect i porównuje z planem. Nie rzuca wyjątku - błąd odczytu trafia do wyniku."""
    try:
        zapisany = klient.get_workout_by_id(str(wid)) or {}
    except Exception as e:  # noqa: BLE001
        return {"trening": w["workoutName"], "workout_id": wid, "zgodny": None,
                "blad": f"nie udało się odczytać treningu: {_opis_bledu(e)}"[:300]}
    roznice = porownaj_trening(w, zapisany)
    return {"trening": w["workoutName"], "workout_id": wid, "zgodny": not roznice,
            "kroki": len(_kroki_do_porownania((w.get("workoutSegments") or [{}])[0].get("workoutSteps"))),
            "roznice": roznice or None}


def wyslij(klient, wyniki: list, nadpisz: bool, log, kontrola: list | None = None) -> dict:
    """Wysyła treningi i wstawia je do kalendarza. log(tekst) dostaje komunikaty postępu.

    Powtarzalne: trening o tej samej nazwie, który już jest w Connect, nie jest dublowany;
    jeśli stoi w kalendarzu na innym dniu - wpis jest przestawiany (najpierw nowy, potem kasowanie starego).
    """
    po_nazwie = {}
    for x in _wszystkie_treningi(klient):
        po_nazwie.setdefault(x.get("workoutName"), []).append(str(x.get("workoutId")))

    kal = {}

    def wpisy_miesiaca(r, m):
        if (r, m) not in kal:
            kal[(r, m)] = _elementy(klient.get_scheduled_workouts(r, m))
        return kal[(r, m)]

    dzis = datetime.date.today()
    wyslane = pominiete = bledy = 0
    for x in wyniki:
        if x["wolne"]:
            continue
        w, d = x["w"], x["data"]
        nazwa = w["workoutName"]
        try:
            ids = po_nazwie.get(nazwa, [])
            if ids and nadpisz:
                for i in ids:
                    klient.delete_workout(i)
                log(f"{nazwa}: skasowano starą wersję (nadpisywanie)")
                ids = []
            if ids:
                wid, nowy = ids[0], False
                pominiete += 1
                log(f"{nazwa}: już jest w Garmin Connect, nie wysyłam drugi raz")
            else:
                wynik = klient.upload_workout(w)
                wid = str(wynik.get("workoutId")) if isinstance(wynik, dict) else None
                if not wid or wid == "None":
                    raise BladGarmin(f"Garmin nie potwierdził zapisu treningu (odpowiedź: {wynik})")
                nowy = True
                wyslane += 1
                log(f"{nazwa}: wysłano")
            if kontrola is not None:                     # odczyt kontrolny: co naprawdę jest w Connect
                k = odczyt_kontrolny(klient, wid, w)
                k["wyslany_teraz"] = nowy
                kontrola.append(k)
                if k["zgodny"] is False:
                    log(f"   kontrola: {len(k['roznice'])} różnic względem planu"
                        + ("" if nowy else " (to starsza wersja - wyślij z nadpisz=true)"))
                elif k["zgodny"]:
                    log("   kontrola: zgodny z planem")

            if not d:
                continue
            miesiace = {(d.year, d.month)}
            if not nowy:                                  # stary wpis może stać w najbliższych miesiącach
                for k in range(5):
                    mm = dzis.month - 1 + k
                    miesiace.add((dzis.year + mm // 12, mm % 12 + 1))
            znalezione, przeskanowano = [], 0
            for r, m in sorted(miesiace):
                el = wpisy_miesiaca(r, m)
                przeskanowano += len(el)
                for it in el:
                    if _pasuje(it, wid, nazwa):
                        znalezione.append({"id": it.get("id") or it.get("scheduledWorkoutId"),
                                           "data": str(it.get("date") or "")[:10]})
            if not nowy and not znalezione:
                log(f"   kalendarz: nie znalazłem istniejących wpisów tego treningu "
                    f"(przejrzałem {przeskanowano} pozycji); jeśli stoi gdzieś w kalendarzu, usuń go ręcznie")
            if any(z["data"] == d.isoformat() for z in znalezione):
                log(f"   kalendarz: już na {d.isoformat()}")
            else:
                klient.schedule_workout(wid, d.isoformat())    # najpierw nowy wpis, potem kasowanie starych
                log(f"   kalendarz: wstawiono na {d.isoformat()}")
            for z in znalezione:
                if z["data"] != d.isoformat():
                    if z["id"]:
                        klient.unschedule_workout(z["id"])
                        log(f"   kalendarz: usunięto stary wpis z {z['data']}")
                    else:
                        log(f"   kalendarz: stary wpis z {z['data']} zostaje (brak id) - usuń go ręcznie")
        except Exception as e:
            bledy += 1
            log(f"{nazwa}: BŁĄD - {_opis_bledu(e)}")
    return {"wyslane": wyslane, "pominiete": pominiete, "bledy": bledy}
