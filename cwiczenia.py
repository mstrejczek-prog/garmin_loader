# -*- coding: utf-8 -*-
"""
Wyszukiwanie ćwiczeń siłowych w katalogu Garmin Connect (ok. 1500 ćwiczeń, nazwy angielskie).

Plan może podawać nazwę z Garmin Connect ("Barbell Back Squat"), popularną polską nazwę ("przysiad ze sztangą")
albo samą kategorię Garmina ("kategoria": "ROW"), gdy dokładnego ćwiczenia w katalogu nie ma.
"""
from __future__ import annotations

import difflib
import re

# Słownik aliasów: nazwa z planu (po polsku albo inna nazwa angielska) -> dokładna nazwa w katalogu Garmina.
# Klucze są porównywane po normalizacji (_klucz: małe litery, bez polskich znaków, spacji, myślników, apostrofów).
# Aliasy mają pierwszeństwo przed katalogiem (np. „Farmer's Walk” -> „Farmer's Carry”, specyfikacja 2026-12-11).
# Nowy alias dopisuj tylko po sprawdzeniu w sprawdz_plan, że cel istnieje w katalogu (pilnuje tego test).
ALIASY = {
    # --- polskie nazwy
    "przysiad": "Barbell Back Squat",
    "przysiad ze sztanga": "Barbell Back Squat",
    "przysiad ze sztanga na plecach": "Barbell Back Squat",
    "przysiad przedni": "Barbell Front Squat",
    "przysiad goblet": "Goblet Squat",
    "przysiad bulgarski": "Dumbbell Bulgarian Split Squat",
    "przysiad z wyskokiem": "Jump Squat",
    "martwy ciag": "Barbell Deadlift",
    "martwy ciag rumunski": "Romanian Deadlift",
    "rdl": "Romanian Deadlift",
    "martwy ciag sumo": "Sumo Deadlift",
    "wyciskanie lezac": "Barbell Bench Press",
    "wyciskanie sztangi lezac": "Barbell Bench Press",
    "wyciskanie sztangi na lawce skosnej": "Incline Barbell Bench Press",
    "wyciskanie hantli lezac": "Dumbbell Bench Press",
    "wyciskanie hantli na lawce skosnej": "Incline Dumbbell Bench Press",
    "wyciskanie zolnierskie": "Barbell Overhead Press",
    "wyciskanie nad glowe": "Barbell Overhead Press",
    "ohp": "Barbell Overhead Press",
    "push press": "Barbell Push Press",
    "arnoldki": "Arnold Press",
    "podciaganie": "Pull-up",
    "podciaganie nachwytem": "Pull-up",
    "podciaganie podchwytem": "Chin-up",
    "sciaganie drazka": "Lat Pull-down",
    "sciaganie drazka wyciagu": "Lat Pull-down",
    "wioslowanie sztanga": "Barbell Row",
    "wioslowanie hantla": "Dumbbell Row",
    "wioslowanie hantlem": "Dumbbell Row",
    "wioslowanie na wyciagu": "Seated Cable Row",
    "uginanie ramion ze sztanga": "Barbell Biceps Curl",
    "uginanie ramion z hantlami": "Dumbbell Biceps Curl",
    "prostowanie ramion nad glowa": "Overhead Dumbbell Triceps Extension",
    "pompki": "Push-up",
    "dipy": "Body-weight Dip",
    "wznosy bokiem": "Dumbbell Lateral Raise",
    "rozpietki": "Dumbbell Fly",
    "hip thrust": "Barbell Hip Thrust with Bench",
    "wykroki chodzone": "Walking Lunge",
    "wejscia na skrzynie": "Dumbbell Step-up",
    "suwnica": "Leg Press",
    "wyciskanie na suwnicy": "Leg Press",
    "uginanie nog": "Leg Curl",
    "prostowanie nog": "Leg Extensions",
    "wspiecia na palce": "Standing Calf Raise",
    "wspiecia na palce jednonoz": "Single-leg Standing Calf Raise",
    "deska": "Plank",
    "deska boczna": "Side Plank",
    "unoszenie nog w zwisie": "Hanging Leg Raise",
    "spacer farmera": "Farmer's Carry",
    "skok na skrzynie": "Box Jump",
    "swing kettlebell": "Kettlebell Swing",
    "szrugsy": "Barbell Shrug",
    "burpees": "Burpee",
    "wspinaczka": "Mountain Climber",
    # --- specyfikacja 2026-12-11 (sprawdzone w sprawdz_plan, dają dokładną nazwę Garmina)
    "incline dumbbell row": "Chest Supported Dumbbell Row",
    "wioslowanie na lawce skosnej": "Chest Supported Dumbbell Row",
    "one arm dumbbell row": "One-arm Bent-over Row",
    "wioslowanie jednoracz": "One-arm Bent-over Row",
    "lying dumbbell triceps extension": "Dumbbell Lying Triceps Extension",
    "francuskie hantlami": "Dumbbell Lying Triceps Extension",
    "wyciskanie francuskie hantlami": "Dumbbell Lying Triceps Extension",
    "cable triceps pushdown": "Triceps Press-down",
    "triceps pushdown": "Triceps Press-down",
    "prostowanie na wyciagu": "Triceps Press-down",
    "prostowanie ramion na wyciagu": "Triceps Press-down",
    "rope triceps pushdown": "Rope Press-down",
    "cable rope triceps pushdown": "Rope Press-down",
    "rope pushdown": "Rope Press-down",
    "prostowanie na wyciagu z lina": "Rope Press-down",
    "pallof press": "Cable Core Press",
    "band pull apart": "Banded Pull Apart",
    "open book": "Thoracic Rotation",
    "suitcase carry": "Farmer's Carry",
    "farmers walk": "Farmer's Carry",
    "side lying hip abduction": "Side-lying Leg Raise",
    "odwodzenie lezac na boku": "Side-lying Leg Raise",
    "single leg glute bridge": "Single-leg Hip Raise",
    "most jednonoz": "Single-leg Hip Raise",
    "kneeling hip flexor stretch": "Lunging Hip Flexor Stretch",
    "zginacz biodra w polkleku": "Lunging Hip Flexor Stretch",
    "odwodzenie na wyciagu w staniu": "Standing Cable Hip Abduction",
}
ALIASY_PL = ALIASY            # stara nazwa (zgodność)


def _norm(t) -> str:
    return " ".join(str(t).strip().lower().translate(str.maketrans("ąćęłńóśźż", "acelnoszz")).replace("-", " ").split())


def _klucz(t) -> str:
    """Klucz dokładnego dopasowania: małe litery, bez polskich znaków, spacji, myślników, apostrofów i podkreśleń.
    „Farmer's Carry”, „farmers carry” i „FARMERS_CARRY” dają ten sam klucz."""
    t = str(t).strip().lower().translate(str.maketrans("ąćęłńóśźż", "acelnoszz"))
    return re.sub(r"[\s\-'’`_.]", "", t)


def _katalog():
    from garminconnect import exercises
    return exercises


_INDEKS: dict = {}


def _indeks():
    """(nazwa -> ćwiczenie, nazwa techniczna -> lista ćwiczeń, alias -> ćwiczenie) po kluczu _klucz."""
    if not _INDEKS:
        k = _katalog()
        po_nazwie = {_klucz(e["name"]): e for e in k.EXERCISES}
        po_technicznej: dict = {}
        for e in k.EXERCISES:
            if e["exercise"]:
                po_technicznej.setdefault(_klucz(e["exercise"]), []).append(e)
        aliasy = {}
        for alias, cel in ALIASY.items():
            e = po_nazwie.get(_klucz(cel))
            if e:                                   # alias do nieistniejącej nazwy jest pomijany (pilnuje test)
                aliasy[_klucz(alias)] = e
        _INDEKS.update(nazwa=po_nazwie, techniczna=po_technicznej, alias=aliasy)
    return _INDEKS


def podpowiedzi(nazwa: str, n: int = 4) -> list[str]:
    """Podobne nazwy z katalogu - tylko do pokazania w podglądzie, nigdy do automatycznego dopasowania."""
    k = _katalog()
    nn = _norm(nazwa)
    slowa = [s for s in nn.split() if len(s) > 2]
    wynik = []
    if nn:
        wynik += [e["name"] for e in k.EXERCISES if e["exercise"] and nn in _norm(e["name"])][:n]
    wynik += difflib.get_close_matches(nazwa, [e["name"] for e in k.EXERCISES if e["exercise"]], n=n, cutoff=0.6)
    if len(wynik) < n and slowa:                    # wszystkie dłuższe słowa nazwy występują w nazwie z katalogu
        wynik += [e["name"] for e in k.EXERCISES
                  if e["exercise"] and all(s in _norm(e["name"]).split() for s in slowa)][:n]
    out = []
    for x in wynik:
        if x not in out:
            out.append(x)
    return out[:n]


def _wynik(e: dict, uwaga=None, podp=None) -> dict:
    return {"name": e["name"], "category": e["category"], "exercise": e["exercise"], "uwaga": uwaga,
            "tylko_kategoria": not e["exercise"], "podpowiedzi": podp or []}


def znajdz(nazwa: str, kategoria: str | None = None) -> dict:
    """-> {"name", "category", "exercise", "uwaga", "tylko_kategoria", "podpowiedzi"};
    rzuca ValueError z komunikatem po polsku.

    Kolejność (bez dopasowania częściowego - specyfikacja 2026-12-11):
    1. słownik aliasów (ALIASY), 2. dokładna nazwa z katalogu po normalizacji, 3. nazwa techniczna
    (BARBELL_BACK_SQUAT), 4. sama kategoria z pola „kategoria” - z ostrzeżeniem i podpowiedziami.
    Podobne nazwy są tylko podpowiedzią, nigdy nie są przypisywane automatycznie.
    """
    k = _katalog()
    nazwa = str(nazwa or "").strip()
    if not nazwa:
        raise ValueError("ćwiczenie bez nazwy (pole „cwiczenie”)")
    ind = _indeks()
    kl = _klucz(nazwa)
    wynik = ind["alias"].get(kl) or ind["nazwa"].get(kl)
    if not wynik and re.fullmatch(r"[A-Z0-9_]+", nazwa):     # nazwa techniczna tylko w zapisie technicznym
        techn = ind["techniczna"].get(kl, [])
        if kategoria:
            kat_t = str(kategoria).strip().upper().replace(" ", "_")
            techn = [e for e in techn if e["category"] == kat_t] or techn
        if len(techn) == 1:
            wynik = techn[0]
    if wynik and wynik["exercise"]:
        return _wynik(wynik)
    if wynik:                                       # w katalogu jest tylko kategoria (np. „Bench Press”)
        return _wynik(wynik, uwaga=f"Ćwiczenie: {nazwa} (w Garmin tylko kategoria {wynik['category']})",
                      podp=podpowiedzi(nazwa))

    podp = podpowiedzi(nazwa)
    if kategoria:
        kat = str(kategoria).strip().upper().replace(" ", "_")
        if kat not in k.CATEGORIES:
            raise ValueError(f"nieznana kategoria „{kategoria}” (przykłady: SQUAT, DEADLIFT, BENCH_PRESS, ROW, "
                             f"PULL_UP, SHOULDER_PRESS, CURL, PLANK, CORE, LUNGE, CARRY, HIP_STABILITY, STRETCH)")
        return {"name": f"{nazwa} (kategoria {kat})", "category": kat, "exercise": "",
                "uwaga": f"Ćwiczenie: {nazwa} (w Garmin tylko kategoria {kat})", "tylko_kategoria": True,
                "podpowiedzi": podp}

    wskazowka = (f" Podobne w katalogu (sprawdź, czy to na pewno to samo): {', '.join(podp)}." if podp else "")
    raise ValueError(
        f"ćwiczenia „{nazwa}” nie ma w katalogu Garmin ani w słowniku aliasów.{wskazowka} Wpisz nazwę dokładnie "
        f"jak w Garmin Connect (np. Barbell Back Squat) albo dodaj do ćwiczenia pole \"kategoria\", "
        f"np. \"kategoria\": \"ROW\" (zegarek pokaże wtedy samą kategorię).")
