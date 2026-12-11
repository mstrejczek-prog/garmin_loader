# -*- coding: utf-8 -*-
"""
Odczyt danych z Garmin Connect (ta sama nieoficjalna biblioteka i ten sam token, co wysyłka planów).

Odpowiedzi Garmina są duże i nieudokumentowane, więc każda funkcja zwraca zwięzłe podsumowanie
wyciągnięte "defensywnie" (brakujące pole = None, a nie błąd). Gdy podsumowanie czegoś nie
zawiera, narzędzia MCP mogą zwrócić surową odpowiedź (przyciętą) - patrz przytnij().
"""
from __future__ import annotations

import datetime
import json
from typing import Any

MAX_DNI_AKTYWNOSCI = 92
MAX_DNI_WELLNESS = 92
POLA_WELLNESS_DOMYSLNE = ("podsumowanie", "sen", "hrv")
CZAS_WELLNESS_S = 75             # bezpiecznik: serwer ma 120 s na odpowiedź
MAX_SUROWE_ZNAKI = 20000


class BladDanych(Exception):
    pass


# ----------------------------------------------------------------- pomocnicze

def g(d: Any, sciezka: str, domyslne=None):
    """Bezpieczne d["a"]["b"][0]["c"] dla sciezki "a.b.0.c"."""
    for k in sciezka.split("."):
        if isinstance(d, dict):
            d = d.get(k)
        elif isinstance(d, list) and k.isdigit() and int(k) < len(d):
            d = d[int(k)]
        else:
            return domyslne
        if d is None:
            return domyslne
    return d


def _r(x, n=1):
    return round(x, n) if isinstance(x, (int, float)) else x


def _min(sek):
    return round(sek / 60, 1) if isinstance(sek, (int, float)) else None


def _h(sek):
    return round(sek / 3600, 2) if isinstance(sek, (int, float)) else None


def _bez_none(d: dict) -> dict:
    return {k: v for k, v in d.items() if v is not None and v != {} and v != []}


def data_lub_dzis(tekst) -> datetime.date:
    if not tekst:
        return datetime.date.today()
    try:
        return datetime.date.fromisoformat(str(tekst))
    except ValueError:
        raise BladDanych(f"Zła data „{tekst}” (format RRRR-MM-DD)")


def zakres(od, do, domyslnie_dni: int, max_dni: int) -> tuple[datetime.date, datetime.date]:
    koniec = data_lub_dzis(do)
    poczatek = data_lub_dzis(od) if od else koniec - datetime.timedelta(days=domyslnie_dni - 1)
    if poczatek > koniec:
        raise BladDanych("Data „od” jest późniejsza niż „do”")
    if (koniec - poczatek).days + 1 > max_dni:
        raise BladDanych(f"Za długi zakres - najwyżej {max_dni} dni naraz (Garmin limituje zapytania)")
    return poczatek, koniec


def przytnij(dane: Any, limit: int = MAX_SUROWE_ZNAKI) -> Any:
    """Surowa odpowiedź Garmina, przycięta do rozsądnej wielkości."""
    tekst = json.dumps(dane, ensure_ascii=False, default=str)
    if len(tekst) <= limit:
        return dane
    return {"przycieto": True, "rozmiar_znakow": len(tekst), "poczatek": tekst[:limit]}


def _dni(poczatek, koniec):
    d = poczatek
    while d <= koniec:
        yield d
        d += datetime.timedelta(days=1)


# ----------------------------------------------------------------- aktywności

def _aktywnosc(a: dict) -> dict:
    return _bez_none({
        "id": a.get("activityId"),
        "nazwa": a.get("activityName"),
        "sport": g(a, "activityType.typeKey"),
        "start": a.get("startTimeLocal"),
        "czas_min": _min(a.get("duration")),
        "czas_ruchu_min": _min(a.get("movingDuration")),
        "dystans_km": _r((a.get("distance") or 0) / 1000, 2) if a.get("distance") else None,
        "przewyzszenie_m": _r(a.get("elevationGain"), 0),
        "hr_sr": a.get("averageHR"),
        "hr_max": a.get("maxHR"),
        "moc_sr_w": _r(a.get("avgPower"), 0),
        "moc_np_w": _r(a.get("normPower"), 0),
        "tss": _r(a.get("trainingStressScore"), 0),
        "if": _r(a.get("intensityFactor"), 2),
        "kadencja_sr": _r(a.get("averageRunningCadenceInStepsPerMinute") or a.get("averageBikingCadenceInRevPerMinute"), 0),
        "predkosc_sr_kmh": _r(a["averageSpeed"] * 3.6, 1) if a.get("averageSpeed") else None,
        "te_tlenowy": _r(a.get("aerobicTrainingEffect"), 1),
        "te_beztlenowy": _r(a.get("anaerobicTrainingEffect"), 1),
        "obciazenie": _r(a.get("activityTrainingLoad"), 0),
        "rpe": _rpe(a.get("directWorkoutRpe")),
        "samopoczucie": _samopoczucie(a.get("directWorkoutFeel")),
        "kcal": _r(a.get("calories"), 0),
        "tempo_basen_100m_s": _r(100 / a["averageSpeed"], 0) if a.get("averageSpeed") and g(a, "activityType.typeKey", "").endswith("swimming") else None,
    })


def aktywnosci(klient, od=None, do=None, sport: str | None = None) -> list[dict]:
    poczatek, koniec = zakres(od, do, 14, MAX_DNI_AKTYWNOSCI)
    lista = klient.get_activities_by_date(poczatek.isoformat(), koniec.isoformat(), sport or None) or []
    return [_aktywnosc(a) for a in lista]


SAMOPOCZUCIE = {0: "bardzo słabo", 25: "słabo", 50: "normalnie", 75: "dobrze", 100: "bardzo dobrze"}


def _rpe(v):
    """Garmin trzyma RPE jako 10-100 (RPE 8 = 80)."""
    return _r(v / 10, 1) if isinstance(v, (int, float)) and v > 0 else None


def _samopoczucie(v):
    if not isinstance(v, (int, float)):
        return None
    return SAMOPOCZUCIE.get(int(round(v / 25.0)) * 25)


def _tempo_km(mps):
    return _mps_na_tempo(mps, 1000.0) if isinstance(mps, (int, float)) and mps > 0 else None


def _tempo_100m(mps):
    return _mps_na_tempo(mps, 100.0) if isinstance(mps, (int, float)) and mps > 0 else None


def _okrazenie(l: dict, sport: str = "") -> dict:
    plyw = "swim" in sport
    bieg = "run" in sport or sport in ("trail_running", "treadmill_running")
    w = {
        "nr": l.get("lapIndex"),
        "czas_min": _min(l.get("duration")),
        "dystans_km": _r((l.get("distance") or 0) / 1000, 3 if plyw else 2) if l.get("distance") else None,
        "hr_sr": _r(l.get("averageHR"), 0),
        "hr_max": _r(l.get("maxHR"), 0),
        "moc_sr_w": _r(l.get("averagePower"), 0),
        "moc_max_w": _r(l.get("maxPower"), 0),
        "moc_np_w": _r(l.get("normalizedPower"), 0),
        "predkosc_sr_kmh": _r(l["averageSpeed"] * 3.6, 1) if l.get("averageSpeed") else None,
        "tempo_min_km": _tempo_km(l.get("averageSpeed")) if bieg else None,
        "kadencja_sr": _r(l.get("averageRunCadence") or l.get("averageBikeCadence") or l.get("averageSwimCadence"), 0),
        "przewyzszenie_m": _r(l.get("elevationGain"), 0),
        "typ": l.get("intensityType"),
    }
    if plyw and not l.get("numberOfActiveLengths") and not l.get("distance"):
        return _bez_none({"nr": w["nr"], "typ": "przerwa", "czas_min": w["czas_min"], "hr_sr": w["hr_sr"]})
    if plyw:
        w.update({
            "styl": (l.get("swimStroke") or "").lower() or None,
            "dlugosci": l.get("numberOfActiveLengths"),
            "tempo_100m": _tempo_100m(l.get("averageMovingSpeed") or l.get("averageSpeed")),
            "swolf": _r(l.get("averageSWOLF"), 0),
            "ruchy_na_dlugosc": _r(l.get("averageStrokes"), 1),
        })
    return _bez_none(w)


def _dlugosc(x: dict) -> dict:
    return {"nr": x.get("lengthIndex"), "styl": (x.get("swimStroke") or "").lower() or None,
            "czas_s": _r(x.get("duration"), 1), "tempo_100m": _tempo_100m(x.get("averageSpeed")),
            "ruchy": x.get("totalNumberOfStrokes"), "swolf": _r(x.get("averageSWOLF"), 0),
            "hr_sr": _r(x.get("averageHR"), 0)}


def _f_na_c(f):
    return _r((f - 32) * 5 / 9, 1) if isinstance(f, (int, float)) else None


def trening(klient, activity_id, dlugosci: bool = False) -> dict:
    """Szczegóły jednej aktywności: podsumowanie, RPE, okrążenia, strefy HR i mocy, pływanie, dynamika biegu,
    pogoda, sprzęt. Sekcje, które nie dotyczą sportu, mają wartość null."""
    aid = str(activity_id).strip()
    if not aid.isdigit():
        raise BladDanych("activity_id musi być liczbą (z narzędzia aktywnosci)")
    a = klient.get_activity(aid) or {}
    s = a.get("summaryDTO") or {}
    sport = g(a, "activityTypeDTO.typeKey") or ""
    plyw, bieg = "swim" in sport, "run" in sport
    wynik = {
        "id": a.get("activityId"),
        "nazwa": a.get("activityName"),
        "sport": sport or None,
        "start": s.get("startTimeLocal"),
        "opis": a.get("description"),
        "podsumowanie": _bez_none({
            "czas_min": _min(s.get("duration")),
            "czas_ruchu_min": _min(s.get("movingDuration")),
            "dystans_km": _r((s.get("distance") or 0) / 1000, 2) if s.get("distance") else None,
            "przewyzszenie_m": _r(s.get("elevationGain"), 0),
            "hr_sr": _r(s.get("averageHR"), 0),
            "hr_max": _r(s.get("maxHR"), 0),
            "moc_sr_w": _r(s.get("averagePower"), 0),
            "moc_np_w": _r(s.get("normalizedPower"), 0),
            "moc_max_w": _r(s.get("maxPower"), 0),
            "tss": _r(s.get("trainingStressScore"), 0),
            "if": _r(s.get("intensityFactor"), 2),
            "praca_kj": _r((s["totalWork"] / 1000) if s.get("totalWork") and s["totalWork"] > 10000 else s.get("totalWork"), 0),
            "predkosc_sr_kmh": _r(s["averageSpeed"] * 3.6, 1) if s.get("averageSpeed") else None,
            "tempo_min_km": _tempo_km(s.get("averageMovingSpeed") or s.get("averageSpeed")) if bieg else None,
            "tempo_gap_min_km": _tempo_km(s.get("avgGradeAdjustedSpeed")) if bieg else None,
            "kadencja_sr": _r(s.get("averageRunCadence") or s.get("averageBikeCadence"), 0),
            "oddech_sr": _r(s.get("avgRespirationRate"), 0),
            "te_tlenowy": _r(s.get("trainingEffect"), 1),
            "te_beztlenowy": _r(s.get("anaerobicTrainingEffect"), 1),
            "te_opis": s.get("trainingEffectLabel"),
            "obciazenie": _r(s.get("activityTrainingLoad"), 0),
            "temp_sr_c": _r(s.get("averageTemperature"), 0),
            "kcal": _r(s.get("calories"), 0),
            "body_battery_zmiana": s.get("differenceBodyBattery"),
        }),
        "rpe": _rpe(s.get("directWorkoutRpe")),
        "samopoczucie": _samopoczucie(s.get("directWorkoutFeel")),
        "zgodnosc_z_planem_proc": s.get("directWorkoutComplianceScore"),
        "plywanie": _bez_none({
            "basen_m": _r(s.get("poolLength"), 0),
            "dlugosci_aktywne": s.get("numberOfActiveLengths"),
            # averageSpeed liczy też przerwy - tempo z dystansu i czasu ruchu
            "tempo_100m": _tempo_100m(s["distance"] / s["movingDuration"]) if s.get("distance") and s.get("movingDuration")
            else _tempo_100m(s.get("averageSpeed")),
            "tempo_100m_z_przerwami": _tempo_100m(s.get("averageSpeed")),
            "swolf_sr": _r(s.get("averageSWOLF"), 0),
            "ruchy_na_dlugosc_sr": _r(s.get("averageStrokes"), 1),
            "ruchy_razem": s.get("totalNumberOfStrokes"),
            "kadencja_sr": _r(s.get("averageSwimCadence"), 0),
        }) if plyw else None,
        "dynamika_biegu": _bez_none({
            "kontakt_z_podlozem_ms": _r(s.get("groundContactTime"), 0),
            "balans_lewa_proc": _r(s.get("groundContactBalanceLeft"), 1),
            "oscylacja_pionowa_cm": _r(s.get("verticalOscillation"), 1),
            "ratio_pionowe_proc": _r(s.get("verticalRatio"), 1),
            "dlugosc_kroku_m": _r(s["strideLength"] / 100, 2) if s.get("strideLength") else None,
            "moc_biegowa_sr_w": _r(s.get("averagePower"), 0),
            "kadencja_sr": _r(s.get("averageRunCadence"), 0),
        }) or None if bieg else None,
        "okrazenia": None, "strefy_hr": None, "strefy_mocy": None, "pogoda": None, "sprzet": None,
    }
    bledy = {}
    try:
        laps = (klient.get_activity_splits(aid) or {}).get("lapDTOs") or []
        wynik["okrazenia"] = [_okrazenie(l, sport) for l in laps[:60]]
        if plyw and wynik["plywanie"] is not None:
            # tempo pływania bez przerw: suma czasu i dystansu samych długości basenu
            dl = [x for l in laps for x in (l.get("lengthDTOs") or []) if x.get("distance") and x.get("duration")]
            if dl:
                wynik["plywanie"]["tempo_100m"] = _tempo_100m(sum(x["distance"] for x in dl) / sum(x["duration"] for x in dl))
                # mediana z długości: odporna na odpoczynek przy ścianie bez naciśnięcia przycisku
                # (zegarek liczy wtedy długość 25 m trwającą np. 3 minuty)
                predk = sorted(x["distance"] / x["duration"] for x in dl)
                m = len(predk) // 2
                wynik["plywanie"]["tempo_100m_mediana"] = _tempo_100m(predk[m] if len(predk) % 2 else (predk[m - 1] + predk[m]) / 2)
        if plyw and dlugosci:
            wynik["dlugosci"] = [_dlugosc(x) for l in laps for x in (l.get("lengthDTOs") or [])][:200]
    except Exception as e:  # noqa: BLE001 - brak okrążeń nie przekreśla reszty
        bledy["okrazenia"] = str(e)[:200]
    for klucz, metoda, jedn in (("strefy_hr", "get_activity_hr_in_timezones", "od_bpm"),
                                ("strefy_mocy", "get_activity_power_in_timezones", "od_w")):
        try:
            st = getattr(klient, metoda)(aid) or []
            if any(z.get("secsInZone") for z in st):
                wynik[klucz] = [{"strefa": z.get("zoneNumber"), jedn: z.get("zoneLowBoundary"),
                                 "min": _min(z.get("secsInZone"))} for z in st]
        except Exception as e:  # noqa: BLE001
            bledy[klucz] = str(e)[:200]
    try:
        p = klient.get_activity_weather(aid) or {}
        if p.get("temp") is not None:
            # Garmin podaje pogodę w jednostkach imperialnych (°F, mph)
            wynik["pogoda"] = {"temp_c": _f_na_c(p.get("temp")), "odczuwalna_c": _f_na_c(p.get("apparentTemp")),
                               "wilgotnosc_proc": p.get("relativeHumidity"),
                               "wiatr_kmh": _r(p["windSpeed"] * 1.609, 0) if p.get("windSpeed") is not None else None,
                               "wiatr_kierunek": (p.get("windDirectionCompassPoint") or "").upper() or None,
                               "opis": g(p, "weatherTypeDTO.desc")}
    except Exception as e:  # noqa: BLE001
        bledy["pogoda"] = str(e)[:200]
    try:
        sp = klient.get_activity_gear(aid) or []
        if sp:
            wynik["sprzet"] = [{"nazwa": x.get("displayName") or x.get("customMakeModel"),
                                "model": x.get("customMakeModel"), "typ": x.get("gearTypeName"),
                                "status": x.get("gearStatusName"),
                                "limit_km": _r(x["maximumMeters"] / 1000, 0) if x.get("maximumMeters") else None}
                               for x in sp]
    except Exception as e:  # noqa: BLE001
        bledy["sprzet"] = str(e)[:200]
    if bledy:
        wynik["bledy"] = bledy
    return wynik


# ----------------------------------------------------------------- strumienie (próbkowane)

METRYKI_STRUMIENI = {
    "hr": (["directHeartRate"], 1, 0),
    "moc_w": (["directPower"], 1, 0),
    "kadencja": (["directBikeCadence", "directDoubleCadence", "directRunCadence"], 1, 0),
    "predkosc_kmh": (["directSpeed"], 3.6, 1),
    "wysokosc_m": (["directElevation"], 1, 1),
    "temperatura_c": (["directAirTemperature"], 1, 1),
    "dystans_m": (["sumDistance"], 1, 0),
    "kontakt_ms": (["directGroundContactTime"], 1, 0),
    "oscylacja_cm": (["directVerticalOscillation"], 1, 1),
    "dlugosc_kroku_cm": (["directStrideLength"], 1, 0),
    "ratio_pionowe_proc": (["directVerticalRatio"], 1, 1),
    "oddech": (["directRespirationRate"], 1, 0),
}
DOMYSLNE_STRUMIENIE = ["hr", "moc_w", "kadencja", "predkosc_kmh", "wysokosc_m"]
MAX_PUNKTOW = 1500


def strumienie(klient, activity_id, metryki=None, krok_s=10) -> dict:
    """Przebieg w czasie wybranych metryk, próbkowany co krok_s sekund (Garmin próbkuje po swojej stronie)."""
    aid = _id(activity_id, "activity_id")
    try:
        krok = max(1, int(krok_s or 10))
    except (TypeError, ValueError):
        raise BladDanych("krok_s musi być liczbą sekund")
    metryki = metryki or DOMYSLNE_STRUMIENIE
    zle = [m for m in metryki if m not in METRYKI_STRUMIENI]
    if zle:
        raise BladDanych(f"Nieznane metryki: {', '.join(zle)}. Dostępne: {', '.join(METRYKI_STRUMIENI)}")
    s = (klient.get_activity(aid) or {}).get("summaryDTO") or {}
    czas = float(s.get("elapsedDuration") or s.get("duration") or 3600)
    punkty = int(min(MAX_PUNKTOW, max(10, czas // krok)))
    d = klient.get_activity_details(aid, maxchart=punkty, maxpoly=0) or {}
    idx = {m.get("key"): m.get("metricsIndex") for m in d.get("metricDescriptors") or []}
    kol, zrodla = ["czas_s"], [(idx.get("sumElapsedDuration"), 1, 0)]
    pominiete = []
    for m in metryki:
        klucze, mnoznik, miejsca = METRYKI_STRUMIENI[m]
        k = next((x for x in klucze if x in idx), None)
        if k is None:
            pominiete.append(m)
            continue
        kol.append(m)
        zrodla.append((idx[k], mnoznik, miejsca))
    wiersze = []
    for wpis in d.get("activityDetailMetrics") or []:
        v = wpis.get("metrics") or []
        wiersz = []
        for i, mn, mc in zrodla:
            x = v[i] if i is not None and i < len(v) else None
            wiersz.append(round(x * mn, mc) if isinstance(x, (int, float)) else None)
        wiersze.append(wiersz)
    return {
        "activity_id": int(aid), "kolumny": kol, "wiersze": wiersze, "punktow": len(wiersze),
        "krok_s_przyblizony": round(czas / len(wiersze), 1) if wiersze else None,
        "brak_metryk": pominiete or None,
        "uwaga": "Do analiz 1 Hz użyj pliku FIT (pobierz_fit → ingest_fit.py).",
    }


# ----------------------------------------------------------------- skład ciała

def _g_na_kg(v):
    return _r(v / 1000, 1) if isinstance(v, (int, float)) else None


def sklad_ciala(klient, od=None, do=None, nawodnienie: bool = False) -> dict:
    poczatek, koniec = zakres(od, do, 30, 366)
    d = klient.get_body_composition(poczatek.isoformat(), koniec.isoformat()) or {}
    dni = []
    for x in d.get("dateWeightList") or []:
        dni.append({"data": x.get("calendarDate"), "masa_kg": _g_na_kg(x.get("weight")),
                    "tkanka_tluszczowa_proc": _r(x.get("bodyFat"), 1), "masa_miesniowa_kg": _g_na_kg(x.get("muscleMass")),
                    "masa_kostna_kg": _g_na_kg(x.get("boneMass")), "woda_proc": _r(x.get("bodyWater"), 1),
                    "bmi": _r(x.get("bmi"), 1), "zrodlo": x.get("sourceType")})
    wynik = {"od": poczatek.isoformat(), "do": koniec.isoformat(), "pomiary": dni,
             "srednia": {"masa_kg": _g_na_kg(g(d, "totalAverage.weight")),
                         "tkanka_tluszczowa_proc": _r(g(d, "totalAverage.bodyFat"), 1)}}
    if not dni:
        wynik["uwaga"] = "Brak pomiarów w Garmin Connect w tym okresie (waga Index albo wpis ręczny)."
    if nawodnienie:
        if (koniec - poczatek).days > 30:
            raise BladDanych("Nawodnienie dzień po dniu: najwyżej 31 dni naraz")
        wynik["nawodnienie"] = []
        for dz in _dni(poczatek, koniec):
            try:
                h = klient.get_hydration_data(dz.isoformat()) or {}
                wynik["nawodnienie"].append({"data": dz.isoformat(), "wypite_ml": h.get("valueInML"),
                                             "cel_ml": h.get("goalInML")})
            except Exception as e:  # noqa: BLE001
                wynik["nawodnienie"].append({"data": dz.isoformat(), "blad": str(e)[:100]})
    return wynik


# ----------------------------------------------------------------- historia metryk

KOLUMNY_HISTORII = ["data", "vo2max_bieg", "vo2max_rower", "status", "obciazenie_ostre", "obciazenie_przewlekle",
                    "acwr", "gotowosc", "gotowosc_poziom", "hrv_noc", "hrv_7d", "hrv_status", "hrv_norma_dol",
                    "hrv_norma_gora", "hr_spoczynkowe", "endurance_score", "hill_score", "ftp_rower_w",
                    "prog_hr", "prog_tempo_min_km", "prog_moc_biegowa_w"]


def historia_metryk(klient, od=None, do=None, agregacja=None) -> dict:
    """Dzienna albo tygodniowa tabela metryk formy (do 1 roku)."""
    poczatek, koniec = zakres(od, do, 90, 366)
    agregacja = agregacja or ("tydzien" if (koniec - poczatek).days > 92 else "dzien")
    if agregacja not in ("dzien", "tydzien"):
        raise BladDanych("agregacja: dzien albo tydzien")
    o, k = poczatek.isoformat(), koniec.isoformat()
    dni: dict[str, dict] = {}
    bledy = {}

    def dzien(dt):
        dt = str(dt)[:10]
        return dni.setdefault(dt, {"data": dt})

    def zrodlo(nazwa, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            bledy[nazwa] = str(e)[:150]

    def vo2():
        for x in klient.get_max_metrics_range(o, k) or []:
            for sport, kl in (("generic", "vo2max_bieg"), ("cycling", "vo2max_rower")):
                v = x.get(sport) or {}
                if v.get("calendarDate") and v.get("vo2MaxPreciseValue"):
                    if sport == "generic" and str(v.get("sport") or "").upper() == "CYCLING":
                        continue                     # „generic” bywa kopią rowerowego
                    dzien(v["calendarDate"])[kl] = v["vo2MaxPreciseValue"]

    def status():
        rep = (klient.get_weekly_training_status(o, k) or {}).get("reportData") or {}
        for wpisy in rep.values():
            for x in wpisy or []:
                if x.get("primaryTrainingDevice") is False:
                    continue
                a = x.get("acuteTrainingLoadDTO") or {}
                dzien(x["calendarDate"]).update({
                    "status": x.get("trainingStatusFeedbackPhrase"),
                    "obciazenie_ostre": a.get("dailyTrainingLoadAcute"),
                    "obciazenie_przewlekle": a.get("dailyTrainingLoadChronic"),
                    "acwr": _r(a.get("dailyAcuteChronicWorkloadRatio"), 2)})

    def gotowosc():
        lista = klient.get_training_readiness_range(o, k) or []
        for x in sorted(lista, key=lambda y: (y.get("inputContext") != "AFTER_WAKEUP_RESET", y.get("timestamp") or "")):
            d = dzien(x["calendarDate"])
            if "gotowosc" not in d:                  # poranna wartość ma pierwszeństwo
                d["gotowosc"], d["gotowosc_poziom"] = x.get("score"), x.get("level")

    def hrv():
        for x in (klient.get_hrv_data_range(o, k) or {}).get("hrvSummaries") or []:
            dzien(x["calendarDate"]).update({
                "hrv_noc": x.get("lastNightAvg"), "hrv_7d": x.get("weeklyAvg"), "hrv_status": x.get("status"),
                "hrv_norma_dol": g(x, "baseline.balancedLow"), "hrv_norma_gora": g(x, "baseline.balancedUpper")})

    def rhr():
        for x in klient.get_rhr_daily(o, k) or []:
            if x.get("value") is not None:
                dzien(x["calendarDate"])["hr_spoczynkowe"] = _r(x["value"], 0)

    def endurance():
        e = klient.get_endurance_score(o, k, aggregation="daily") or {}
        for dt, v in (e.get("groupMap") or {}).items():
            dzien(dt)["endurance_score"] = v.get("groupAverage")

    def hill():
        for x in (klient.get_hill_score(o, k) or {}).get("hillScoreDTOList") or []:
            if x.get("primaryTrainingDevice") is not False:
                dzien(x["calendarDate"])["hill_score"] = x.get("overallScore")

    def ftp():
        f = klient.get_functional_threshold_power_range(o, k, sport="CYCLING") or []
        for x in (f if isinstance(f, list) else f.get("values") or []):
            dt, v = x.get("calendarDate") or x.get("from"), x.get("value") or x.get("functionalThresholdPower")
            if dt and v:
                dzien(dt)["ftp_rower_w"] = _r(v, 0)

    def prog():
        lt = klient.get_lactate_threshold(latest=False, start_date=o, end_date=k) or {}
        for x in lt.get("heart_rate") or []:
            if x.get("value"):
                dzien(x.get("from") or x.get("calendarDate"))["prog_hr"] = _r(x["value"], 0)
        for x in lt.get("speed") or []:
            if x.get("value"):
                # Garmin podaje prędkość progu w (m/s)/10, np. 0.383 = 3.83 m/s = 4:21/km
                v = x["value"] * 10 if x["value"] < 2 else x["value"]
                dzien(x.get("from") or x.get("calendarDate"))["prog_tempo_min_km"] = _tempo_km(v)
        for x in lt.get("power") or []:
            if x.get("value"):
                dzien(x.get("from") or x.get("calendarDate"))["prog_moc_biegowa_w"] = _r(x["value"], 0)

    for nazwa, fn in (("vo2max", vo2), ("status", status), ("gotowosc", gotowosc), ("hrv", hrv),
                      ("hr_spoczynkowe", rhr), ("endurance_score", endurance), ("hill_score", hill),
                      ("ftp", ftp), ("prog_mleczanowy", prog)):
        zrodlo(nazwa, fn)

    wiersze = [dni[d] for d in sorted(dni) if o <= d <= k]
    if agregacja == "tydzien":
        tyg: dict[str, list] = {}
        for w in wiersze:
            dt = datetime.date.fromisoformat(w["data"])
            pon = (dt - datetime.timedelta(days=dt.weekday())).isoformat()
            tyg.setdefault(pon, []).append(w)
        agreg = []
        for pon, lista in sorted(tyg.items()):
            r = {"data": pon}
            for kol in KOLUMNY_HISTORII[1:]:
                wart = [w[kol] for w in lista if w.get(kol) is not None]
                if not wart:
                    r[kol] = None
                elif isinstance(wart[0], (int, float)):
                    r[kol] = _r(sum(wart) / len(wart), 1)
                else:
                    r[kol] = wart[-1]                # tekst (status) - ostatni w tygodniu
            agreg.append(r)
        wiersze = agreg
    kolumny = [c for c in KOLUMNY_HISTORII if c == "data" or any(w.get(c) is not None for w in wiersze)]
    return {"od": o, "do": k, "agregacja": agregacja, "kolumny": kolumny,
            "wiersze": [[w.get(c) for c in kolumny] for w in wiersze],
            "puste_zrodla": [c for c in KOLUMNY_HISTORII[1:] if c not in kolumny] or None,
            "bledy": bledy or None}


# ----------------------------------------------------------------- kalendarz

def _elementy(dane):
    if isinstance(dane, list):
        return dane
    if isinstance(dane, dict):
        for k in ("calendarItems", "workouts", "items", "scheduledWorkouts"):
            if isinstance(dane.get(k), list):
                return dane[k]
    return []


def kalendarz(klient, od=None, do=None) -> list[dict]:
    """Treningi zaplanowane w kalendarzu Garmin Connect (bez wykonanych aktywności)."""
    poczatek = data_lub_dzis(od)
    koniec = data_lub_dzis(do) if do else poczatek + datetime.timedelta(days=13)
    if koniec < poczatek:
        raise BladDanych("Data „od” jest późniejsza niż „do”")
    if (koniec - poczatek).days > 92:
        raise BladDanych("Za długi zakres - najwyżej 3 miesiące naraz")
    miesiace, d = [], poczatek.replace(day=1)
    while d <= koniec:
        miesiace.append((d.year, d.month))
        d = (d + datetime.timedelta(days=32)).replace(day=1)
    wynik = []
    for r, m in miesiace:
        for it in _elementy(klient.get_scheduled_workouts(r, m)):
            dzien = str(it.get("date") or "")[:10]
            if not dzien or not (poczatek.isoformat() <= dzien <= koniec.isoformat()):
                continue
            if it.get("itemType") not in (None, "workout"):
                continue
            wynik.append(_bez_none({
                "data": dzien,
                "nazwa": it.get("title") or it.get("workoutName") or it.get("name"),
                "sport": it.get("sportTypeKey"),
                "workout_id": it.get("workoutId"),
                "wpis_id": it.get("id") or it.get("scheduledWorkoutId"),
                "czas_min": _min(it.get("duration") or it.get("estimatedDurationInSecs")),
            }))
    # Garmin potrafi zwrócić ten sam wpis kalendarza dwa razy (np. w odpowiedzi dla dwóch miesięcy)
    unikalne, widziane = [], set()
    for x in wynik:
        klucz = x.get("wpis_id") or (x["data"], x.get("nazwa"), x.get("workout_id"))
        if klucz not in widziane:
            widziane.add(klucz)
            unikalne.append(x)
    unikalne.sort(key=lambda x: x["data"])
    return unikalne


# ----------------------------------------------------------------- wellness i gotowość

def _dzien_wellness(klient, dzien: datetime.date, pola=POLA_WELLNESS_DOMYSLNE) -> dict:
    ds = dzien.isoformat()
    wynik: dict[str, Any] = {"data": ds}
    bledy = {}

    try:
        u = (klient.get_user_summary(ds) if "podsumowanie" in pola else None) or {}
        wynik.update({
            "hr_spoczynkowe": u.get("restingHeartRate"),
            "hr_spoczynkowe_7d": u.get("lastSevenDaysAvgRestingHeartRate"),
            "stres_sr": u.get("averageStressLevel"),
            "bb_max": u.get("bodyBatteryHighestValue"),
            "bb_min": u.get("bodyBatteryLowestValue"),
            "bb_po_nocy": u.get("bodyBatteryAtWakeTime") or u.get("bodyBatteryMostRecentValue"),
            "kroki": u.get("totalSteps"),
            "kcal_aktywne": u.get("activeKilocalories"),
            "minuty_intensywne": (u.get("moderateIntensityMinutes") or 0) + 2 * (u.get("vigorousIntensityMinutes") or 0)
            if u.get("moderateIntensityMinutes") is not None or u.get("vigorousIntensityMinutes") is not None else None,
            "oddech_sr": u.get("avgWakingRespirationValue"),
            "spo2_sr": u.get("averageSpo2"),
        })
    except Exception as e:  # noqa: BLE001
        bledy["podsumowanie"] = str(e)[:200]

    try:
        s = (klient.get_sleep_data(ds) if "sen" in pola else None) or {}
        dto = s.get("dailySleepDTO") or {}
        wynik.update({
            "sen_h": _h(dto.get("sleepTimeSeconds")),
            "sen_gleboki_h": _h(dto.get("deepSleepSeconds")),
            "sen_rem_h": _h(dto.get("remSleepSeconds")),
            "sen_czuwanie_h": _h(dto.get("awakeSleepSeconds")),
            "sleep_score": g(dto, "sleepScores.overall.value"),
            "sen_hr_sr": _r(dto.get("avgHeartRate"), 0),
            "sen_stres_sr": _r(dto.get("avgSleepStress"), 0),
            "hrv_noc": s.get("avgOvernightHrv"),
            "bb_zmiana_w_nocy": s.get("bodyBatteryChange"),
        })
    except Exception as e:  # noqa: BLE001
        bledy["sen"] = str(e)[:200]

    try:
        h = (klient.get_hrv_data(ds) if "hrv" in pola else None) or {}
        hs = h.get("hrvSummary") or {}
        wynik.update({
            "hrv_noc": hs.get("lastNightAvg") or wynik.get("hrv_noc"),
            "hrv_7d": hs.get("weeklyAvg"),
            "hrv_status": hs.get("status"),
            "hrv_norma": [g(hs, "baseline.balancedLow"), g(hs, "baseline.balancedUpper")]
            if g(hs, "baseline.balancedLow") else None,
        })
    except Exception as e:  # noqa: BLE001
        bledy["hrv"] = str(e)[:200]

    if bledy:
        wynik["bledy"] = bledy
    return _bez_none(wynik)


POLA_WELLNESS = ("podsumowanie", "sen", "hrv")


def wellness(klient, od=None, do=None, pola=None) -> Any:
    """Dzień po dniu: sen, HRV, tętno spoczynkowe, Body Battery, stres, kroki (do 92 dni).
    pola - które źródła pobrać (podsumowanie, sen, hrv); mniej źródeł = mniej zapytań do Garmina."""
    import time as _time
    poczatek, koniec = zakres(od, do, 7, MAX_DNI_WELLNESS)
    pola = list(pola or POLA_WELLNESS)
    zle = [p for p in pola if p not in POLA_WELLNESS]
    if zle:
        raise BladDanych(f"Nieznane pola: {', '.join(zle)}. Dostępne: {', '.join(POLA_WELLNESS)}")
    start, wynik = _time.monotonic(), []
    for d in _dni(poczatek, koniec):
        if _time.monotonic() - start > CZAS_WELLNESS_S:
            return {"dni": wynik, "przerwano": True,
                    "kontynuuj_od": d.isoformat(),
                    "uwaga": "Garmin odpowiada wolno - pobrano część dni. Wywołaj ponownie z od = kontynuuj_od "
                             "albo ogranicz pola."}
        wynik.append(_dzien_wellness(klient, d, pola))
    return wynik


def gotowosc(klient, dzien=None) -> dict:
    """Training Readiness, Training Status (obciążenie ostre/przewlekłe) i VO2max na dany dzień."""
    ds = data_lub_dzis(dzien).isoformat()
    wynik: dict[str, Any] = {"data": ds}

    try:
        tr = klient.get_training_readiness(ds) or []
        tr = tr[0] if isinstance(tr, list) and tr else (tr if isinstance(tr, dict) else {})
        wynik["training_readiness"] = _bez_none({
            "wynik": tr.get("score"),
            "poziom": tr.get("level"),
            "opis": tr.get("feedbackShort") or tr.get("feedbackLong"),
            "sen_wynik": tr.get("sleepScore"),
            "regeneracja_h": _h((tr.get("recoveryTime") or 0) * 60) if tr.get("recoveryTime") else None,
            "hrv_czynnik_proc": tr.get("hrvFactorPercent"),
            "obciazenie_ostre": tr.get("acuteLoad"),
            "obciazenie_czynnik_proc": tr.get("acwrFactorPercent"),
            "stres_historia_proc": tr.get("stressHistoryFactorPercent"),
        })
    except Exception as e:  # noqa: BLE001
        wynik["training_readiness_blad"] = str(e)[:200]

    try:
        ts = klient.get_training_status(ds) or {}
        dane_urz = g(ts, "mostRecentTrainingStatus.latestTrainingStatusData") or {}
        st = next(iter(dane_urz.values()), {}) if isinstance(dane_urz, dict) else {}
        acwr = st.get("acuteTrainingLoadDTO") or {}
        bilans = g(ts, "mostRecentTrainingLoadBalance.metricsTrainingLoadBalanceDTOMap") or {}
        bil = next(iter(bilans.values()), {}) if isinstance(bilans, dict) else {}
        wynik["training_status"] = _bez_none({
            "status": st.get("trainingStatusFeedbackPhrase"),
            "obciazenie_ostre": acwr.get("dailyTrainingLoadAcute"),
            "obciazenie_przewlekle": acwr.get("dailyTrainingLoadChronic"),
            "acwr": _r(acwr.get("dailyAcuteChronicWorkloadRatio"), 2),
            "acwr_status": acwr.get("acwrStatus"),
            "obc_4tyg_tlenowe_niskie": _r(bil.get("monthlyLoadAerobicLow"), 0),
            "obc_4tyg_tlenowe_wysokie": _r(bil.get("monthlyLoadAerobicHigh"), 0),
            "obc_4tyg_beztlenowe": _r(bil.get("monthlyLoadAnaerobic"), 0),
            "bilans_opis": bil.get("trainingBalanceFeedbackPhrase"),
            "vo2max_bieg": g(ts, "mostRecentVO2Max.generic.vo2MaxPreciseValue"),
            "vo2max_rower": g(ts, "mostRecentVO2Max.cycling.vo2MaxPreciseValue"),
        })
    except Exception as e:  # noqa: BLE001
        wynik["training_status_blad"] = str(e)[:200]

    return wynik


def strefy_garmin(klient) -> dict:
    """Strefy tętna/mocy i FTP zapisane w profilu Garmin Connect (jeśli konto je udostępnia)."""
    wynik = {}
    for nazwa, metoda in (("strefy_tetna", "get_heart_rate_zones"), ("strefy_mocy", "get_power_zones"),
                          ("ftp", "get_cycling_ftp"), ("prog_mleczanowy", "get_lactate_threshold")):
        try:
            wynik[nazwa] = przytnij(getattr(klient, metoda)(), 6000)
        except Exception as e:  # noqa: BLE001
            wynik[nazwa + "_blad"] = str(e)[:200]
    return wynik


# ----------------------------------------------------------------- serie siłowe, plan treningu, plan vs wykonanie

TYPY_KROKU = {"warmup": "rozgrzewka", "cooldown": "schlodzenie", "interval": "interwal", "recovery": "przerwa",
              "rest": "odpoczynek", "repeat": "powtorz", "other": "inny", "main": "glowny"}


def _kg(v):
    """Ciężar z Garmina -> kg. Garmin podaje go raz w gramach (20000.0), raz w kg - rozróżniamy po wielkości."""
    if not isinstance(v, (int, float)) or v < 0:
        return None
    return round(v / 1000.0, 2) if v > 400 else round(float(v), 2)


def _cwiczenie(kat, nazwa) -> str | None:
    if not kat and not nazwa:
        return None
    if kat and nazwa and nazwa != kat:
        return f"{kat} / {nazwa}"
    return kat or nazwa


def _id(x, opis: str) -> str:
    s = str(x if x is not None else "").strip()
    if not s.isdigit():
        raise BladDanych(f"{opis} musi być liczbą")
    return s


def _niepelna_nazwa(kat, naz) -> bool:
    return not kat or str(kat).upper() == "UNKNOWN" or not naz or naz == kat


def _uzupelnij_nazwy_z_planu(klient, aid: str, lista: list[dict]) -> str | None:
    """Garmin czasem rozpoznaje tylko kategorię („PULL_UP”, „ROW”) albo „UNKNOWN”. Jeśli aktywność była
    zrobiona z treningu z kalendarza, bierzemy nazwę ćwiczenia z kroku planu (przez wktStepIndex)."""
    a = klient.get_activity(aid) or {}
    wid = a.get("associatedWorkoutId") or g(a, "summaryDTO.associatedWorkoutId") or g(a, "metadataDTO.associatedWorkoutId")
    if not wid:
        return None
    w = klient.get_workout_by_id(str(wid)) or {}
    kroki, kolejnosc_fit = {}, []
    for seg in w.get("workoutSegments") or []:
        for k in _kroki(seg.get("workoutSteps"), "")[1]:
            kroki[k["nr_kroku"]] = k
        kolejnosc_fit += _indeksy_fit(seg.get("workoutSteps"))
    mapy = {"stepOrder-1": lambda i: i + 1,
            "fit": lambda i: kolejnosc_fit[i] if 0 <= i < len(kolejnosc_fit) else None}

    def trafienia(f):
        return sum(1 for x in lista if x["typ"] == "aktywna" and x["krok_planu"] is not None and x["_kat"]
                   and (kroki.get(f(x["krok_planu"])) or {}).get("_kategoria") == x["_kat"])
    f = mapy[max(mapy, key=lambda m: trafienia(mapy[m]))]
    for x in lista:
        if x["typ"] != "aktywna" or x["krok_planu"] is None or not _niepelna_nazwa(x["_kat"], x["_naz"]):
            continue
        k = kroki.get(f(x["krok_planu"]))
        if k and k.get("cwiczenie"):
            x["cwiczenie"] = k["cwiczenie"]
            x["nazwa_z_planu"] = True
    return str(wid)


PODEJRZANA_SERIA_S = 5        # seria krótsza = najpewniej podwójne kliknięcie (specyfikacja 2026-12-11)


def _podejrzana(czas_s) -> bool:
    return isinstance(czas_s, (int, float)) and czas_s < PODEJRZANA_SERIA_S


def serie(klient, activity_id, z_planu: bool = True) -> dict:
    """Serie siłowe aktywności (ćwiczenie, powtórzenia, ciężar, czas) + podsumowanie per ćwiczenie i tonaż.
    Niepełne nazwy ćwiczeń są uzupełniane z kroku planu (nazwa_z_planu=true), gdy trening był z kalendarza."""
    aid = _id(activity_id, "activity_id")
    dane = klient.get_activity_exercise_sets(aid) or {}
    surowe = dane.get("exerciseSets") if isinstance(dane, dict) else dane
    lista = []
    for i, s in enumerate(surowe or [], 1):
        ex = (s.get("exercises") or [{}])
        ex = max(ex, key=lambda e: e.get("probability") or 0) if ex else {}
        aktywna = str(s.get("setType") or "").upper() == "ACTIVE"
        lista.append({
            "nr": i,
            "typ": "aktywna" if aktywna else "przerwa",
            "cwiczenie": _cwiczenie(ex.get("category"), ex.get("name")) if aktywna else None,
            "powtorzenia": s.get("repetitionCount") if aktywna else None,
            "ciezar_kg": _kg(s.get("weight")) if aktywna else None,
            "czas_s": _r(s.get("duration"), 0),
            "start_utc": s.get("startTime"),
            "krok_planu": s.get("wktStepIndex"),
            "_kat": ex.get("category"), "_naz": ex.get("name"),
        })
        if aktywna and _podejrzana(lista[-1]["czas_s"]):
            lista[-1]["podejrzana"] = True
            lista[-1]["uwaga"] = (f"seria krótsza niż {PODEJRZANA_SERIA_S} s - najpewniej podwójne kliknięcie; "
                                  "nie liczona do podsumowania i tonażu")
    workout_id = None
    if z_planu and any(x["typ"] == "aktywna" and _niepelna_nazwa(x["_kat"], x["_naz"]) for x in lista):
        try:
            workout_id = _uzupelnij_nazwy_z_planu(klient, aid, lista)
        except Exception:  # noqa: BLE001 - brak planu nie przekreśla serii
            workout_id = None
    per = {}
    for x in lista:
        x.pop("_kat"), x.pop("_naz")
        if x["typ"] != "aktywna" or x.get("podejrzana"):
            continue
        p = per.setdefault(x["cwiczenie"] or "nieznane", {"serie": 0, "powtorzenia": 0, "ciezary": [], "tonaz_kg": 0.0})
        p["serie"] += 1
        p["powtorzenia"] += x["powtorzenia"] or 0
        if x["ciezar_kg"]:
            p["ciezary"].append(x["ciezar_kg"])
            p["tonaz_kg"] += (x["powtorzenia"] or 0) * x["ciezar_kg"]
    cwiczenia = []
    for nazwa, p in per.items():
        c = p.pop("ciezary")
        cwiczenia.append({"cwiczenie": nazwa, **p, "tonaz_kg": round(p["tonaz_kg"], 1),
                          "ciezar_max_kg": max(c) if c else None,
                          "ciezar_sr_kg": round(sum(c) / len(c), 1) if c else None})
    aktywne = [x for x in lista if x["typ"] == "aktywna" and not x.get("podejrzana")]
    podejrzane = [x["nr"] for x in lista if x.get("podejrzana")]
    return {
        "activity_id": int(aid),
        "nazwy_uzupelnione_z_planu": workout_id is not None and any(x.get("nazwa_z_planu") for x in lista),
        "podsumowanie": {"serie_aktywne": len(aktywne),
                         "powtorzenia": sum(x["powtorzenia"] or 0 for x in aktywne),
                         "tonaz_kg": round(sum(c["tonaz_kg"] for c in cwiczenia), 1),
                         "serie_podejrzane": len(podejrzane),
                         **({"serie_podejrzane_nr": podejrzane} if podejrzane else {})},
        "cwiczenia": cwiczenia,
        "serie": lista,
    }


def _mps_na_tempo(v, na=1000.0):
    if not isinstance(v, (int, float)) or v <= 0:
        return None
    s = round(na / v)
    return f"{s // 60}:{s % 60:02d}"


def _cel(typ: dict | None, v1, v2, strefa, sport: str) -> str | None:
    klucz = (typ or {}).get("workoutTargetTypeKey")
    if not klucz or klucz == "no.target":
        return None
    if klucz == "heart.rate.zone":
        return f"HR strefa {strefa}" if strefa else f"HR {v1:g}-{v2:g} bpm" if v1 and v2 else "HR"
    if klucz == "power.zone":
        return f"moc strefa {strefa}" if strefa else f"moc {v1:g}-{v2:g} W" if v1 and v2 else "moc"
    if klucz == "pace.zone":
        na = 100.0 if sport.endswith("swimming") else 1000.0
        jedn = "/100m" if na == 100 else "/km"
        a, b = _mps_na_tempo(v1, na), _mps_na_tempo(v2, na)
        return f"tempo {a}-{b} {jedn}" if a and b else "tempo"
    if klucz == "speed.zone":
        return f"prędkość {v1 * 3.6:.1f}-{v2 * 3.6:.1f} km/h" if v1 and v2 else "prędkość"
    if klucz == "cadence":
        return f"kadencja {v1:g}-{v2:g}" if v1 and v2 else "kadencja"
    if klucz == "swim.css.offset":
        return f"CSS {v1:+g} s/100m" if v1 is not None else "CSS"
    return klucz


def _krok_planu(s: dict, sport: str) -> dict:
    end = g(s, "endCondition.conditionTypeKey")
    val = s.get("endConditionValue")
    return {
        "nr_kroku": s.get("stepOrder"),
        "typ": TYPY_KROKU.get(g(s, "stepType.stepTypeKey"), g(s, "stepType.stepTypeKey")),
        "cwiczenie": _cwiczenie(s.get("category"), s.get("exerciseName")),
        "powtorzenia": int(val) if end == "reps" and val else None,
        "ciezar_kg": _kg(s.get("weightValue")),
        "czas_s": _r(val, 0) if end == "time" else None,
        "dystans_m": _r(val, 0) if end == "distance" else None,
        "przycisk": True if end == "lap.button" else None,
        "cel": _cel(s.get("targetType"), s.get("targetValueOne"), s.get("targetValueTwo"), s.get("zoneNumber"), sport),
        "cel_dodatkowy": _cel(s.get("secondaryTargetType"), s.get("secondaryTargetValueOne"),
                              s.get("secondaryTargetValueTwo"), s.get("secondaryZoneNumber"), sport),
        "notatka": s.get("description"),
        "_kategoria": s.get("category"),
    }


def _kroki(lista, sport, mnoznik=1):
    """Kroki Garmina -> (drzewo do pokazania, płaska lista kroków wykonawczych z krotnością)."""
    drzewo, plaskie = [], []
    for s in sorted(lista or [], key=lambda x: x.get("stepOrder") or 0):
        if s.get("type") == "RepeatGroupDTO" or g(s, "stepType.stepTypeKey") == "repeat":
            n = int(s.get("numberOfIterations") or 1)
            d, p = _kroki(s.get("workoutSteps"), sport, mnoznik * n)
            drzewo.append({"nr_kroku": s.get("stepOrder"), "typ": "powtorz", "powtorzenia_bloku": n, "kroki": d})
            plaskie += p
        else:
            k = _krok_planu(s, sport)
            plaskie.append({**k, "_krotnosc": mnoznik})
            drzewo.append({x: y for x, y in k.items() if not x.startswith("_")})
    return drzewo, plaskie


def _indeksy_fit(lista, wynik=None):
    """Kolejność kroków w pliku FIT (krok powtórzenia stoi PO swoich dzieciach) -> lista stepOrder."""
    wynik = [] if wynik is None else wynik
    for s in sorted(lista or [], key=lambda x: x.get("stepOrder") or 0):
        if s.get("type") == "RepeatGroupDTO" or g(s, "stepType.stepTypeKey") == "repeat":
            _indeksy_fit(s.get("workoutSteps"), wynik)
        wynik.append(s.get("stepOrder"))
    return wynik


def _workout(klient, workout_id) -> dict:
    return klient.get_workout_by_id(_id(workout_id, "workout_id")) or {}


def plan_treningu(klient, workout_id, _w: dict | None = None) -> dict:
    """Kroki zaplanowanego treningu (biblioteka Treningi w Garmin Connect)."""
    w = _w if _w is not None else _workout(klient, workout_id)
    sport = g(w, "sportType.sportTypeKey") or ""
    kroki = []
    for seg in w.get("workoutSegments") or []:
        d, _ = _kroki(seg.get("workoutSteps"), sport)
        kroki += d
    return {
        "workout_id": w.get("workoutId"),
        "nazwa": w.get("workoutName"),
        "sport": sport or None,
        "opis": w.get("description"),
        "czas_szac_min": _min(w.get("estimatedDurationInSecs")),
        "dystans_szac_km": _r((w.get("estimatedDistanceInMeters") or 0) / 1000, 2) if w.get("estimatedDistanceInMeters") else None,
        "kroki": kroki,
    }


def _odchylenie(plan, wykon, prog=0.1):
    if plan in (None, 0) or wykon is None:
        return None
    return abs(wykon - plan) / plan >= prog


def _w_celu(cel: str | None, hr, moc) -> bool | None:
    """Czy średnie HR/moc mieszczą się w celu podanym liczbami (strefy numeryczne pomijamy)."""
    import re
    if not cel:
        return None
    m = re.match(r"(HR|moc) (\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", cel)
    if not m:
        return None
    wart = hr if m.group(1) == "HR" else moc
    if wart is None:
        return None
    return float(m.group(2)) * 0.97 <= wart <= float(m.group(3)) * 1.03


def _data_utworzenia(w: dict) -> str | None:
    return str(w.get("updatedDate") or w.get("createdDate") or "")[:10] or None


def _trening_zrodlowy(klient, w: dict, wid, dzien: str) -> dict:
    """Czy aktywność była zrobiona z treningu zaplanowanego w kalendarzu na ten dzień, czy np. ze starego
    treningu z biblioteki (07.12 zrobiony z „24.11 Siłownia A”, bo nowego nie było w kalendarzu)."""
    wynik = _bez_none({"workout_id": int(wid), "nazwa": w.get("workoutName"),
                       "utworzony": str(w.get("createdDate") or "")[:10] or None,
                       "zmieniony": str(w.get("updatedDate") or "")[:10] or None})
    if not dzien:
        return wynik
    d = datetime.date.fromisoformat(dzien)
    tego_dnia = [it for it in _elementy(klient.get_scheduled_workouts(d.year, d.month))
                 if str(it.get("date") or "")[:10] == dzien and it.get("itemType") in (None, "workout")]
    w_kalendarzu = any(str(it.get("workoutId")) == str(wid) for it in tego_dnia)
    wynik["w_kalendarzu_tego_dnia"] = w_kalendarzu
    inne = [it.get("title") or it.get("workoutName") or it.get("name") for it in tego_dnia
            if str(it.get("workoutId")) != str(wid)]
    if inne:
        wynik["w_kalendarzu_tego_dnia_byly"] = inne
    if not w_kalendarzu:
        zm = _data_utworzenia(w)
        stary = zm and zm < (d - datetime.timedelta(days=3)).isoformat()
        tekst = (f"Wykonano z treningu „{w.get('workoutName')}”" + (f" z {zm}" if zm else "")
                 + f", którego nie było w kalendarzu na {dzien}")
        if inne:
            tekst += f" (w kalendarzu był: {', '.join(str(x) for x in inne)})"
        if stary:
            tekst += ". To starszy trening z biblioteki - ciężary i powtórzenia mogą być nieaktualne"
        wynik["uwaga"] = tekst + "."
    return wynik


def plan_vs_wykonanie(klient, activity_id) -> dict:
    aid = _id(activity_id, "activity_id")
    a = klient.get_activity(aid) or {}
    s = a.get("summaryDTO") or {}
    wid = a.get("associatedWorkoutId") or s.get("associatedWorkoutId") or g(a, "metadataDTO.associatedWorkoutId")
    sport = g(a, "activityTypeDTO.typeKey") or ""
    naglowek = {"activity_id": int(aid), "nazwa": a.get("activityName"), "sport": sport or None,
                "start": s.get("startTimeLocal")}
    if not wid:
        return {**naglowek, "workout_id": None,
                "komunikat": "Ta aktywność nie była wykonana z zaplanowanego treningu (brak associatedWorkoutId), "
                             "więc nie ma z czym jej porównać. Użyj narzędzi trening/serie."}
    w = _workout(klient, wid)
    plan = plan_treningu(klient, wid, w)
    try:
        zrodlo = _trening_zrodlowy(klient, w, wid, str(s.get("startTimeLocal") or "")[:10])
    except Exception:  # noqa: BLE001 - kalendarz to dodatek, nie przekreśla porównania
        zrodlo = None
    plaskie = []
    for seg in w.get("workoutSegments") or []:
        plaskie += _kroki(seg.get("workoutSteps"), plan["sport"] or "")[1]
    wynik = {**naglowek, "workout_id": int(wid), "plan_nazwa": plan["nazwa"]}
    if zrodlo:
        wynik["trening_zrodlowy"] = zrodlo
        if zrodlo.get("uwaga"):
            wynik["uwaga_trening"] = zrodlo.pop("uwaga")

    if "strength" in sport or (plan["sport"] or "").startswith("strength"):
        sr = serie(klient, aid, z_planu=False)
        aktywne = [x for x in sr["serie"] if x["typ"] == "aktywna" and not x.get("podejrzana")]
        podejrzane = [x for x in sr["serie"] if x.get("podejrzana")]
        po_order = {k["nr_kroku"]: k for k in plaskie}
        kolejnosc_fit = []
        for seg in w.get("workoutSegments") or []:
            kolejnosc_fit += _indeksy_fit(seg.get("workoutSteps"))
        # wktStepIndex: sprawdzamy obie konwencje numeracji i wybieramy tę, w której zgadza się więcej kategorii
        mapy = {"stepOrder-1": lambda i: i + 1,
                "fit": lambda i: kolejnosc_fit[i] if 0 <= i < len(kolejnosc_fit) else None}

        def trafienia(f):
            n = 0
            for x in aktywne:
                k = po_order.get(f(x["krok_planu"])) if x["krok_planu"] is not None else None
                if k and k["_kategoria"] and x["cwiczenie"] and x["cwiczenie"].split(" / ")[0] == k["_kategoria"]:
                    n += 1
            return n
        nazwa_mapy = max(mapy, key=lambda m: trafienia(mapy[m]))
        f = mapy[nazwa_mapy]
        wykonane: dict[int, list] = {}
        bez_kroku = []
        for x in aktywne:
            nr = f(x["krok_planu"]) if x["krok_planu"] is not None else None
            if nr in po_order:
                wykonane.setdefault(nr, []).append(x)
            else:
                bez_kroku.append(x)
        tabela = []
        for k in plaskie:
            if not k["cwiczenie"] and not k["powtorzenia"]:
                continue                                     # rozgrzewka/odpoczynek bez ćwiczenia
            sx = wykonane.get(k["nr_kroku"], [])
            pow_wszystkie = [x["powtorzenia"] for x in sx]
            pow_ = [p for p in pow_wszystkie if p is not None]
            cie = [x["ciezar_kg"] for x in sx if x["ciezar_kg"]]
            plan_pow = (k["powtorzenia"] or 0) * k["_krotnosc"] if k["powtorzenia"] else None
            wiersz = {
                "nr_kroku": k["nr_kroku"], "cwiczenie_plan": k["cwiczenie"],
                "cwiczenie_wykonane": sx[0]["cwiczenie"] if sx else None,
                "serie_plan": k["_krotnosc"], "serie_wykonane": len(sx),
                "powtorzenia_plan_seria": k["powtorzenia"], "powtorzenia_wykonane": pow_wszystkie or None,
                "ciezar_plan_kg": k["ciezar_kg"], "ciezar_wykonany_kg": cie or None,
            }
            odch = []
            if len(sx) != k["_krotnosc"]:
                odch.append("liczba serii")
            if plan_pow and _odchylenie(plan_pow, sum(pow_)):
                odch.append("powtórzenia")
            if k["ciezar_kg"] and cie and _odchylenie(k["ciezar_kg"], sum(cie) / len(cie), 0.05):
                odch.append("ciężar")
            wiersz["odchylenie"] = odch or None
            if k["czas_s"] and k["ciezar_kg"] and sx and not cie:
                wiersz["uwaga"] = ("seria na czas: zegarek nie zapisuje ciężaru, brak ciężaru nie jest odchyleniem "
                                   "(zaplanowany ciężar jest w opisie kroku)")
            tabela.append(wiersz)
        wynik.update(rodzaj="silowy", dopasowanie_krokow=nazwa_mapy, kroki=tabela,
                     serie_bez_kroku_planu=bez_kroku or None, podsumowanie=sr["podsumowanie"],
                     serie_podejrzane=[{k: x.get(k) for k in ("nr", "cwiczenie", "powtorzenia", "ciezar_kg", "czas_s")}
                                       for x in podejrzane] or None)
        return wynik

    # wytrzymałość: kolejne kroki planu (rozwinięte powtórzenia) vs kolejne okrążenia
    rozwiniete = [k for k in plaskie for _ in range(k["_krotnosc"])] if all(
        k["_krotnosc"] <= 50 for k in plaskie) else plaskie
    try:
        laps = (klient.get_activity_splits(aid) or {}).get("lapDTOs") or []
    except Exception as e:  # noqa: BLE001
        return {**wynik, "komunikat": f"Nie udało się pobrać okrążeń: {str(e)[:200]}", "plan": plan}
    tabela = []
    for i in range(max(len(rozwiniete), len(laps))):
        k = rozwiniete[i] if i < len(rozwiniete) else None
        l = _okrazenie(laps[i]) if i < len(laps) else None
        czas_w = round(l["czas_min"] * 60) if l and l.get("czas_min") else None
        dyst_w = round(l["dystans_km"] * 1000) if l and l.get("dystans_km") else None
        wiersz = {
            "nr": i + 1,
            "krok_plan": (f"{k['typ']}" + (f" {k['cel']}" if k and k["cel"] else "")) if k else None,
            "czas_plan_s": k["czas_s"] if k else None, "czas_wykonany_s": czas_w,
            "dystans_plan_m": k["dystans_m"] if k else None, "dystans_wykonany_m": dyst_w,
            "cel": k["cel"] if k else None,
            "hr_sr": l.get("hr_sr") if l else None, "moc_sr_w": l.get("moc_sr_w") if l else None,
            "tempo_min_km": _mps_na_tempo(l["predkosc_sr_kmh"] / 3.6) if l and l.get("predkosc_sr_kmh") else None,
        }
        odch = []
        if not k or not l:
            odch.append("brak kroku planu" if not k else "brak okrążenia")
        else:
            if _odchylenie(k["czas_s"], czas_w):
                odch.append("czas")
            if _odchylenie(k["dystans_m"], dyst_w, 0.05):
                odch.append("dystans")
            if _w_celu(k["cel"], wiersz["hr_sr"], wiersz["moc_sr_w"]) is False:
                odch.append("poza celem")
        wiersz["odchylenie"] = odch or None
        tabela.append(wiersz)
    uwaga = None
    if len(laps) != len(rozwiniete):
        uwaga = (f"Liczba okrążeń ({len(laps)}) różni się od liczby kroków planu ({len(rozwiniete)}) - "
                 "np. ręczne naciśnięcie LAP albo pominięty krok; dopasowanie po kolejności może być przesunięte.")
    wynik.update(rodzaj="wytrzymalosc", kroki=tabela, uwaga=uwaga)
    return wynik


# ----------------------------------------------------------------- sprzątanie biblioteki treningów

def _zaplanowane_od_dzis(klient, dni: int = 92) -> dict:
    """workoutId -> daty wpisów w kalendarzu od dziś na `dni` dni naprzód."""
    dzis = datetime.date.today()
    koniec = dzis + datetime.timedelta(days=dni)
    wynik: dict = {}
    d = dzis.replace(day=1)
    while d <= koniec:
        for it in _elementy(klient.get_scheduled_workouts(d.year, d.month)):
            dzien = str(it.get("date") or "")[:10]
            if it.get("workoutId") and dzis.isoformat() <= dzien <= koniec.isoformat():
                wynik.setdefault(str(it["workoutId"]), set()).add(dzien)
        d = (d + datetime.timedelta(days=32)).replace(day=1)
    return wynik


def _biblioteka(klient) -> list[dict]:
    wynik, start = [], 0
    while True:
        strona = klient.get_workouts(start, 100) or []
        wynik.extend(strona)
        if len(strona) < 100 or start > 2000:
            return wynik
        start += 100


def stare_treningi(klient, sport: str | None = "strength_training", starsze_niz_dni: int = 7) -> dict:
    """Treningi z biblioteki Garmin Connect, które nie stoją w kalendarzu od dziś naprzód i nie były zmieniane
    od `starsze_niz_dni` dni - kandydaci do usunięcia (np. „24.11 Siłownia A”, z którego przypadkiem
    zrobiono trening 07.12). Niczego nie usuwa."""
    try:
        n = int(starsze_niz_dni)
    except (TypeError, ValueError):
        raise BladDanych("starsze_niz_dni musi być liczbą")
    granica = (datetime.date.today() - datetime.timedelta(days=max(n, 0))).isoformat()
    zaplanowane = _zaplanowane_od_dzis(klient)
    kandydaci, w_kalendarzu = [], 0
    for x in _biblioteka(klient):
        klucz = g(x, "sportType.sportTypeKey") or ""
        if sport and sport not in klucz:
            continue
        wid = str(x.get("workoutId"))
        if wid in zaplanowane:
            w_kalendarzu += 1
            continue
        zm = str(x.get("updatedDate") or x.get("createdDate") or "")[:10]
        if zm and zm >= granica:
            continue
        kandydaci.append(_bez_none({"workout_id": x.get("workoutId"), "nazwa": x.get("workoutName"),
                                    "sport": klucz or None, "zmieniony": zm or None}))
    kandydaci.sort(key=lambda x: x.get("zmieniony") or "")
    return {"kandydaci": kandydaci, "liczba": len(kandydaci), "pominiete_bo_w_kalendarzu": w_kalendarzu,
            "uwaga": "Pokaż listę użytkownikowi; usuń dopiero po jego potwierdzeniu narzędziem usun_treningi."}


def usun_treningi(klient, workout_ids) -> dict:
    """Usuwa treningi z biblioteki (po potwierdzeniu użytkownika). Odmawia usunięcia treningów, które stoją
    w kalendarzu od dziś naprzód. Wykonane aktywności zostają nietknięte."""
    if not isinstance(workout_ids, list) or not workout_ids:
        raise BladDanych("Podaj workout_ids - listę id z narzędzia stare_treningi")
    if len(workout_ids) > 50:
        raise BladDanych("Najwyżej 50 treningów naraz")
    ids = [_id(x, "workout_id") for x in workout_ids]
    zaplanowane = _zaplanowane_od_dzis(klient)
    usuniete, pominiete, bledy = [], [], []
    for wid in ids:
        if wid in zaplanowane:
            pominiete.append({"workout_id": int(wid), "powod": "w kalendarzu na " + ", ".join(sorted(zaplanowane[wid]))})
            continue
        try:
            klient.delete_workout(wid)
            usuniete.append(int(wid))
        except Exception as e:  # noqa: BLE001
            bledy.append({"workout_id": int(wid), "blad": str(e)[:200]})
    return {"usuniete": usuniete, "pominiete": pominiete or None, "bledy": bledy or None}


# ----------------------------------------------------------------- sprzęt, rekordy, prognozy (P3)

def _czas_hms(sek):
    if not isinstance(sek, (int, float)) or sek <= 0:
        return None
    sek = int(round(sek))
    h, r = divmod(sek, 3600)
    m, s_ = divmod(r, 60)
    return f"{h}:{m:02d}:{s_:02d}" if h else f"{m}:{s_:02d}"


def sprzet(klient, wycofany: bool = False) -> list[dict]:
    """Buty i rowery z przebiegiem, limitem, liczbą aktywności i statusem."""
    try:
        lista = klient.get_gear_list(0, 100, ["ACTIVE", "RETIRED"] if wycofany else None) or []
    except Exception:  # noqa: BLE001 - starsze wersje endpointu nie znają filtra statusu
        lista = klient.get_gear_list(0, 100) or []
    wynik = []
    for x in lista:
        km = _r((x.get("distanceUsedMeters") or 0) / 1000, 0) if x.get("distanceUsedMeters") is not None else None
        limit = _r(x["maxUsageDistanceMeters"] / 1000, 0) if x.get("maxUsageDistanceMeters") else None
        wynik.append({
            "nazwa": x.get("name"), "model": x.get("brand"),
            "typ": {"SHOES": "buty", "BIKE": "rower"}.get(x.get("gearType"), (x.get("gearType") or "").lower() or None),
            "status": {"ACTIVE": "aktywny", "RETIRED": "wycofany"}.get(x.get("status"), x.get("status")),
            "przebieg_km": km, "limit_km": limit,
            "zuzycie_proc": _r(km / limit * 100, 0) if km is not None and limit else None,
            "aktywnosci": x.get("numActivitiesLinked"),
            "czas_h": _r((x.get("durationUsedSeconds") or 0) / 3600, 1) if x.get("durationUsedSeconds") is not None else None,
            "od": x.get("firstUseDate"), "dni_uzycia": x.get("daysUsed"), "uuid": x.get("uuid"),
        })
    return wynik


# typId rekordu -> (sport, opis, jednostka wartości: s = czas, m = dystans, W, kroki, dni)
TYPY_REKORDOW = {
    1: ("bieg", "1 km", "s"), 2: ("bieg", "1 mila", "s"), 3: ("bieg", "5 km", "s"), 4: ("bieg", "10 km", "s"),
    5: ("bieg", "półmaraton", "s"), 6: ("bieg", "maraton", "s"), 7: ("bieg", "najdłuższy bieg", "m"),
    8: ("rower", "najdłuższa jazda", "m"), 9: ("rower", "największe przewyższenie", "przewyzszenie_m"),
    10: ("rower", "najwyższa moc 20 min", "W"), 11: ("rower", "40 km", "s"),
    12: ("kroki", "najwięcej kroków w dniu", "kroki"), 13: ("kroki", "najwięcej kroków w tygodniu", "kroki"),
    14: ("kroki", "najwięcej kroków w miesiącu", "kroki"), 15: ("kroki", "najdłuższa seria celu kroków", "dni"),
    16: ("kroki", "obecna seria celu kroków", "dni"),
    17: ("plywanie", "najdłuższe pływanie", "m"), 18: ("plywanie", "100 m", "s"), 19: ("plywanie", "100 jardów", "s"),
    20: ("plywanie", "400 m", "s"), 21: ("plywanie", "500 jardów", "s"), 22: ("plywanie", "750 m", "s"),
    23: ("plywanie", "1000 m", "s"), 24: ("plywanie", "1500 m", "s"), 25: ("plywanie", "1650 jardów", "s"),
}
DYSTANS_REKORDU_M = {1: 1000, 2: 1609.34, 3: 5000, 4: 10000, 5: 21097.5, 6: 42195, 11: 40000,
                     18: 100, 20: 400, 22: 750, 23: 1000, 24: 1500}


def rekordy(klient, sport: str | None = None) -> list[dict]:
    """Rekordy osobiste z Garmin Connect (bieg, rower, pływanie, kroki)."""
    wynik = []
    for x in klient.get_personal_record() or []:
        typ = x.get("typeId")
        sp, opis, jedn = TYPY_REKORDOW.get(typ, (x.get("activityType") or "inne", f"typ {typ}", None))
        if sport and sp != sport:
            continue
        v = x.get("value")
        w = {"sport": sp, "rekord": opis, "data": (x.get("actStartDateTimeInGMTFormatted") or "")[:10] or None,
             "aktywnosc": x.get("activityName"), "activity_id": x.get("activityId")}
        if jedn == "s":
            w["czas"] = _czas_hms(v)
            dyst = DYSTANS_REKORDU_M.get(typ)
            if dyst and v:
                if sp == "plywanie":
                    w["tempo_100m"] = _tempo_100m(dyst / v)
                elif sp == "bieg":
                    w["tempo_min_km"] = _tempo_km(dyst / v)
                else:
                    w["predkosc_kmh"] = _r(dyst / v * 3.6, 1)
        elif jedn == "m":
            w["dystans_km"] = _r(v / 1000, 2) if v is not None else None
        elif jedn == "W":
            w["moc_w"] = _r(v, 0)
        else:
            w[jedn or "wartosc"] = _r(v, 0)
        wynik.append(w)
    wynik.sort(key=lambda r: (["bieg", "rower", "plywanie", "kroki"].index(r["sport"])
                              if r["sport"] in ("bieg", "rower", "plywanie", "kroki") else 9))
    return wynik


DYSTANSE_PROGNOZ = (("5 km", "time5K", 5000), ("10 km", "time10K", 10000),
                    ("półmaraton", "timeHalfMarathon", 21097.5), ("maraton", "timeMarathon", 42195))


def _prognoza(x: dict) -> dict:
    w = {"data": x.get("calendarDate")}
    for nazwa, klucz, dyst in DYSTANSE_PROGNOZ:
        t = x.get(klucz)
        w[nazwa] = {"czas": _czas_hms(t), "tempo_min_km": _tempo_km(dyst / t) if t else None}
    return w


def prognozy(klient, od=None, do=None) -> dict:
    """Prognozy czasów startowych Garmina (5 km, 10 km, półmaraton, maraton): aktualne i opcjonalnie miesięczne."""
    wynik = {"aktualne": _prognoza(klient.get_race_predictions() or {}),
             "uwaga": "Prognozy Garmina (z VO2max i historii biegów) - szacunek, nie wynik."}
    if od or do:
        poczatek, koniec = zakres(od, do, 180, 366)
        hist = klient.get_race_predictions(poczatek.isoformat(), koniec.isoformat(), "monthly") or []
        wynik["miesiecznie"] = [_prognoza(x) for x in hist]
    return wynik


# ----------------------------------------------------------------- surowe odpowiedzi (diagnostyka)

ZRODLA_SUROWE = {
    "aktywnosc": ("get_activity", "activity_id"),
    "serie": ("get_activity_exercise_sets", "activity_id"),
    "okrazenia": ("get_activity_splits", "activity_id"),
    "okrazenia_typowane": ("get_activity_typed_splits", "activity_id"),
    "strefy_hr": ("get_activity_hr_in_timezones", "activity_id"),
    "strefy_mocy": ("get_activity_power_in_timezones", "activity_id"),
    "pogoda": ("get_activity_weather", "activity_id"),
    "sprzet": ("get_activity_gear", "activity_id"),
    "trening_planowany": ("get_workout_by_id", "workout_id"),
}


# źródła z zakresem dat (od, do) - wywołanie: funkcja(klient, od, do)
ZRODLA_SUROWE_ZAKRES = {
    "szczegoly_strumienie": None,                       # obsługiwane osobno (activity_id + maxchart)
    "sklad_ciala": lambda k, od, do: k.get_body_composition(od, do),
    "vo2max": lambda k, od, do: k.get_max_metrics_range(od, do),
    "gotowosc_zakres": lambda k, od, do: k.get_training_readiness_range(od, do),
    "hrv_zakres": lambda k, od, do: k.get_hrv_data_range(od, do),
    "tetno_spoczynkowe": lambda k, od, do: k.get_rhr_daily(od, do),
    "ftp_rower": lambda k, od, do: k.get_functional_threshold_power_range(od, do, sport="CYCLING"),
    "prog_mleczanowy": lambda k, od, do: k.get_lactate_threshold(latest=False, start_date=od, end_date=do),
    "endurance_score": lambda k, od, do: k.get_endurance_score(od, do),
    "hill_score": lambda k, od, do: k.get_hill_score(od, do),
    "status_tygodniowy": lambda k, od, do: k.get_weekly_training_status(od, do),
    "nawodnienie": lambda k, od, do: k.get_hydration_data(od),
}


ZRODLA_SUROWE_BEZ_ID = {
    "sprzet_lista": lambda k: k.get_gear_list(0, 100),
    "rekordy": lambda k: k.get_personal_record(),
    "prognozy": lambda k: k.get_race_predictions(),
}


def surowe(klient, zrodlo: str, ident=None, od=None, do=None) -> Any:
    if zrodlo in ZRODLA_SUROWE_BEZ_ID:
        return przytnij(ZRODLA_SUROWE_BEZ_ID[zrodlo](klient), 30000)
    if zrodlo == "sprzet_statystyki":
        return przytnij(klient.get_gear_stats(str(ident or "").strip()), 30000)
    if zrodlo == "prognozy_miesieczne":
        poczatek, koniec = zakres(od, do, 180, 366)
        return przytnij(klient.get_race_predictions(poczatek.isoformat(), koniec.isoformat(), "monthly"), 30000)
    if zrodlo == "szczegoly_strumienie":
        return przytnij(klient.get_activity_details(_id(ident, "activity_id"), maxchart=20, maxpoly=0), 30000)
    if zrodlo in ZRODLA_SUROWE_ZAKRES:
        poczatek, koniec = zakres(od, do, 7, 366)
        return przytnij(ZRODLA_SUROWE_ZAKRES[zrodlo](klient, poczatek.isoformat(), koniec.isoformat()), 30000)
    if zrodlo not in ZRODLA_SUROWE:
        raise BladDanych(f"Nieznane źródło „{zrodlo}”. Dostępne: "
                         f"{', '.join(list(ZRODLA_SUROWE) + list(ZRODLA_SUROWE_ZAKRES))}")
    metoda, opis = ZRODLA_SUROWE[zrodlo]
    return przytnij(getattr(klient, metoda)(_id(ident, opis)), 30000)
