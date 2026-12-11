# -*- coding: utf-8 -*-
"""Specyfikacja 2026-12-11: dopasowanie nazw, walidacja (kategoria, ""), przygotowanie do przycisku, listy
wartości w seriach, odczyt kontrolny po wysyłce, podejrzane serie, trening spoza kalendarza, sprzątanie."""
import copy
import datetime
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cwiczenia  # noqa: E402
import garmin_dane  # noqa: E402
import garmin_io  # noqa: E402
import mcp_serwer  # noqa: E402
import plan  # noqa: E402
from tests.test_garmin_io import Atrapa  # noqa: E402
from tests.test_mcp import AtrapaSila, BazaMcp  # noqa: E402
from tests.test_web import AtrapaGarmin  # noqa: E402


def silowy(kroki):
    return plan.wczytaj(json.dumps({"treningi": [{"nazwa": "S", "sport": "silowy", "kroki": kroki}]}))[0]


def kroki_w(x):
    return x["w"]["workoutSegments"][0]["workoutSteps"]


class TestNazwy(unittest.TestCase):
    def test_bez_dopasowania_czesciowego(self):
        for nazwa, zla in (("Dead Hang", "Dead-hang Biceps Curl"), ("Hip Drop", "Suspension Hip Drop"),
                           ("Chest Stretch", "Lying Knee-to-Chest Stretch")):
            with self.subTest(nazwa=nazwa):
                with self.assertRaises(ValueError) as cm:
                    cwiczenia.znajdz(nazwa)
                self.assertIn("Podobne", str(cm.exception))      # podpowiedź, nie przypisanie
                c = cwiczenia.znajdz(nazwa, "STRETCH")
                self.assertEqual(c["exercise"], "")
                self.assertNotEqual(c["name"], zla)

    def test_normalizacja(self):
        self.assertEqual(cwiczenia.znajdz("farmers carry")["exercise"], "FARMERS_CARRY")
        self.assertEqual(cwiczenia.znajdz("single leg hip raise")["exercise"], "SINGLE_LEG_HIP_RAISE")
        self.assertEqual(cwiczenia.znajdz("BARBELL_BACK_SQUAT")["exercise"], "BARBELL_BACK_SQUAT")

    def test_aliasy_ze_specyfikacji(self):
        oczekiwane = {
            "Incline Dumbbell Row": "Chest Supported Dumbbell Row",
            "wiosłowanie na ławce skośnej": "Chest Supported Dumbbell Row",
            "One Arm Dumbbell Row": "One-arm Bent-over Row",
            "Lying Dumbbell Triceps Extension": "Dumbbell Lying Triceps Extension",
            "Cable Triceps Pushdown": "Triceps Press-down",
            "Pallof Press": "Cable Core Press",
            "Band Pull-Apart": "Banded Pull Apart",
            "Open Book": "Thoracic Rotation",
            "Suitcase Carry": "Farmer's Carry",
            "Farmer's Walk": "Farmer's Carry",
            "Side-lying Hip Abduction": "Side-lying Leg Raise",
            "Single Leg Glute Bridge": "Single-leg Hip Raise",
            "most jednonóż": "Single-leg Hip Raise",
            "Kneeling Hip Flexor Stretch": "Lunging Hip Flexor Stretch",
            "zginacz biodra w półklęku": "Lunging Hip Flexor Stretch",
            "odwodzenie na wyciągu w staniu": "Standing Cable Hip Abduction",
        }
        for alias, cel in oczekiwane.items():
            with self.subTest(alias=alias):
                c = cwiczenia.znajdz(alias)
                self.assertEqual(c["name"], cel)
                self.assertTrue(c["exercise"])

    def test_kazdy_alias_wskazuje_cwiczenie_z_katalogu(self):
        for alias, cel in cwiczenia.ALIASY.items():
            with self.subTest(alias=alias):
                self.assertTrue(cwiczenia.znajdz(alias)["exercise"], cel)

    def test_bez_odpowiednika_tylko_z_kategoria(self):
        for nazwa in ("Hip Hike", "Seated Hip Abduction", "Lat Hang", "Doorway Pec Stretch", "Foam Roller Thoracic"):
            with self.subTest(nazwa=nazwa):
                with self.assertRaises(ValueError):
                    cwiczenia.znajdz(nazwa)

    def test_podglad_ostrzega_o_samej_kategorii(self):
        x = silowy([{"cwiczenie": "Dead Hang", "kategoria": "PULL_UP", "czas": "0:30"}])
        self.assertIn("UWAGA", x["wiersze"][0][3])
        self.assertIn("Dead-hang Biceps Curl", x["wiersze"][0][3])


class TestWalidacjaKategorii(unittest.TestCase):
    def test_dwie_te_same_kategorie_rozne_ciezary_to_blad(self):
        with self.assertRaises(plan.BladPlanu) as cm:
            silowy([
                {"cwiczenie": "Wiosło A", "kategoria": "ROW", "serie": 3, "powtorzenia": 10, "ciezar": "17.5kg"},
                {"cwiczenie": "Wiosło B", "kategoria": "ROW", "serie": 3, "powtorzenia": 10, "ciezar": "15kg"},
            ])
        self.assertIn("ROW", str(cm.exception))
        self.assertIn("jedno ćwiczenie", str(cm.exception))

    def test_rozne_powtorzenia_to_blad(self):
        with self.assertRaises(plan.BladPlanu):
            silowy([{"cwiczenie": "X", "kategoria": "CORE", "powtorzenia": 10},
                    {"cwiczenie": "Y", "kategoria": "CORE", "powtorzenia": 12}])

    def test_te_same_wartosci_i_rozne_kategorie_ok(self):
        silowy([{"cwiczenie": "X", "kategoria": "CORE", "powtorzenia": 10},
                {"cwiczenie": "Y", "kategoria": "CORE", "powtorzenia": 10},
                {"cwiczenie": "Z", "kategoria": "ROW", "powtorzenia": 12, "ciezar": 20}])

    def test_nazwa_z_katalogu_i_kategoria_ok(self):
        # ćwiczenie z nazwą Garmina nie koliduje z ćwiczeniem z samą kategorią
        silowy([{"cwiczenie": "Chest Supported Dumbbell Row", "serie": 3, "powtorzenia": 10, "ciezar": "17.5kg"},
                {"cwiczenie": "Wiosło", "kategoria": "ROW", "serie": 3, "powtorzenia": 10, "ciezar": "15kg"}])


class TestPrzygotowanie(unittest.TestCase):
    def test_carry_trzy_serie(self):
        x = silowy([{"cwiczenie": "Farmer's Carry", "serie": 3, "czas": "0:40", "ciezar": "24kg", "przerwa": "1:00"}])
        g = kroki_w(x)[0]
        self.assertEqual(g["numberOfIterations"], 3)
        przyg, cw, odp = g["workoutSteps"]
        self.assertEqual(przyg["endCondition"]["conditionTypeKey"], "lap.button")
        self.assertIn("Farmer's Carry", przyg["description"])
        self.assertEqual((cw["endCondition"]["conditionTypeKey"], cw["endConditionValue"]), ("time", 40.0))
        self.assertEqual(cw["weightValue"], 24000.0)
        self.assertEqual(cw["description"], "24 kg")             # ciężar także w opisie kroku na czas
        self.assertEqual(odp["endConditionValue"], 60.0)
        tekst = plan.pokaz([x])
        self.assertIn("przygotowanie", tekst)

    def test_powtorzenia_domyslnie_bez_przygotowania(self):
        x = silowy([{"cwiczenie": "Barbell Back Squat", "serie": 3, "powtorzenia": 5, "przerwa": "2:00"}])
        self.assertEqual(len(kroki_w(x)[0]["workoutSteps"]), 2)

    def test_przygotowanie_czasem_i_brak(self):
        x = silowy([{"cwiczenie": "Plank", "serie": 2, "czas": "0:45", "przygotowanie": "0:15"}])
        przyg = kroki_w(x)[0]["workoutSteps"][0]
        self.assertEqual((przyg["endCondition"]["conditionTypeKey"], przyg["endConditionValue"]), ("time", 15.0))
        x = silowy([{"cwiczenie": "Plank", "serie": 2, "czas": "0:45", "przygotowanie": "brak"}])
        self.assertEqual(len(kroki_w(x)[0]["workoutSteps"]), 1)
        x = silowy([{"cwiczenie": "Pull-up", "serie": 2, "powtorzenia": 5, "przygotowanie": "przycisk"}])
        self.assertEqual(kroki_w(x)[0]["workoutSteps"][0]["endCondition"]["conditionTypeKey"], "lap.button")

    def test_przerwa_przycisk(self):
        x = silowy([{"cwiczenie": "Barbell Back Squat", "serie": 3, "powtorzenia": 5, "przerwa": "przycisk"}])
        odp = kroki_w(x)[0]["workoutSteps"][1]
        self.assertEqual((odp["stepType"]["stepTypeKey"], odp["endCondition"]["conditionTypeKey"]),
                         ("rest", "lap.button"))
        self.assertIn("przerwa przycisk", x["wiersze"][0][3])

    def test_bledne_przygotowanie(self):
        with self.assertRaises(plan.BladPlanu) as cm:
            silowy([{"cwiczenie": "Plank", "czas": "0:45", "przygotowanie": "kiedyś"}])
        self.assertIn("przygotowanie", str(cm.exception))

    def test_bez_dwoch_przerw_pod_rzad(self):
        x = silowy([
            {"cwiczenie": "Plank", "serie": 3, "czas": "0:45", "przerwa": "1:00"},
            {"cwiczenie": "Side Plank", "serie": 2, "czas": "0:30", "przerwa": "0:30"},
            {"cwiczenie": "Farmer's Carry", "czas": "0:40", "przerwa": "1:00"},
            {"cwiczenie": "Push-up", "powtorzenia": 10},
        ])
        k = kroki_w(x)
        self.assertTrue(k[0]["skipLastRestStep"])                # następny zaczyna się przygotowaniem
        self.assertTrue(k[1]["skipLastRestStep"])
        # pojedyncza seria carry: przerwa zostaje, bo dalej jest ćwiczenie na powtórzenia
        typy = [s["stepType"]["stepTypeKey"] for s in k[2:]]
        self.assertEqual(typy, ["rest", "interval", "rest", "interval"])
        self.assertIn("bez przerwy po ostatniej serii", x["wiersze"][0][3])
        self.assertNotIn("skipLastRestStep", silowy([{"cwiczenie": "Plank", "serie": 3, "czas": "0:45",
                                                      "przerwa": "1:00"}])["w"]["workoutSegments"][0]
                         ["workoutSteps"][0])


class TestListySerii(unittest.TestCase):
    def test_rozne_wartosci_rozwijane(self):
        x = silowy([{"cwiczenie": "Dumbbell Row", "powtorzenia": [10, 10, 12],
                     "ciezar": ["17.5kg", "17.5kg", "15kg"], "przerwa": "1:30"}])
        k = kroki_w(x)
        self.assertEqual([s["type"] for s in k], ["ExecutableStepDTO"] * 6)
        cw = [s for s in k if s["stepType"]["stepTypeKey"] == "interval"]
        self.assertEqual([s["endConditionValue"] for s in cw], [10.0, 10.0, 12.0])
        self.assertEqual([s["weightValue"] for s in cw], [17500.0, 17500.0, 15000.0])
        self.assertEqual(x["wiersze"][0][2], "3 x 10/10/12")
        self.assertIn("17.5/17.5/15 kg", x["wiersze"][0][3])
        self.assertEqual([s["stepOrder"] for s in k], list(range(1, 7)))

    def test_jednakowe_wartosci_w_liscie_to_grupa(self):
        x = silowy([{"cwiczenie": "Dumbbell Row", "powtorzenia": [10, 10], "ciezar": "20kg"}])
        self.assertEqual(kroki_w(x)[0]["numberOfIterations"], 2)

    def test_dlugosc_listy_musi_pasowac(self):
        with self.assertRaises(plan.BladPlanu):
            silowy([{"cwiczenie": "Dumbbell Row", "serie": 4, "powtorzenia": [10, 10, 12]}])
        with self.assertRaises(plan.BladPlanu):
            silowy([{"cwiczenie": "Dumbbell Row", "powtorzenia": [10, 10, 12], "ciezar": ["10kg", "12kg"]}])

    def test_lista_dla_samej_kategorii_z_roznymi_ciezarami_to_blad(self):
        with self.assertRaises(plan.BladPlanu):
            silowy([{"cwiczenie": "Wiosło", "kategoria": "ROW", "powtorzenia": [10, 10], "ciezar": ["17.5", "15"]}])

    def test_format_planu_opisuje_nowe_pola(self):
        t = plan.prompt_ai()
        for fragment in ('"przygotowanie"', '"przycisk"', '"powtorzenia": [10, 10, 12, 12]', "aliasów"):
            self.assertIn(fragment, t)


class AtrapaZOdczytem(Atrapa):
    """Atrapa, która pamięta wgrane treningi i oddaje je jak Garmin (stepId, null-e, pusta nazwa = "")."""

    def __init__(self, *a, psuj=None, **kw):
        super().__init__(*a, **kw)
        self.zapisane = {}
        self.psuj = psuj

    def upload_workout(self, w):
        wynik = super().upload_workout(w)
        z = copy.deepcopy(w)

        def garminizuj(kroki):
            for s in kroki:
                s["stepId"] = 1000 + s["stepOrder"]
                s.setdefault("weightValue", None)
                s.setdefault("skipLastRestStep", None) if s.get("type") == "RepeatGroupDTO" else None
                if "workoutSteps" in s:
                    garminizuj(s["workoutSteps"])
        garminizuj(z["workoutSegments"][0]["workoutSteps"])
        if self.psuj:
            self.psuj(z)
        self.zapisane[str(wynik["workoutId"])] = z
        return wynik

    def get_workout_by_id(self, wid):
        return self.zapisane[str(wid)]


class TestOdczytKontrolny(unittest.TestCase):
    PLAN = {"treningi": [{"nazwa": "Siła K", "sport": "silowy", "kroki": [
        {"cwiczenie": "Triceps Press-down", "serie": 3, "powtorzenia": 15, "ciezar": "12.5kg", "przerwa": "1:00"},
        {"cwiczenie": "Farmer's Carry", "serie": 3, "czas": "0:40", "ciezar": "24kg", "przerwa": "1:00"}]}]}

    def wyslij(self, k):
        kontrola = []
        garmin_io.wyslij(k, plan.wczytaj(json.dumps(self.PLAN)), False, lambda t: None, kontrola)
        return kontrola

    def test_zgodny(self):
        kontrola = self.wyslij(AtrapaZOdczytem())
        self.assertEqual(len(kontrola), 1)
        self.assertTrue(kontrola[0]["zgodny"], kontrola[0])

    def test_roznice(self):
        def psuj(z):
            cw = z["workoutSegments"][0]["workoutSteps"][0]["workoutSteps"][0]
            cw["weightValue"] = 7500.0
            cw["exerciseName"] = ""
        kontrola = self.wyslij(AtrapaZOdczytem(psuj=psuj))
        self.assertFalse(kontrola[0]["zgodny"])
        tekst = " ".join(kontrola[0]["roznice"])
        self.assertIn("ciężar", tekst)
        self.assertIn("ćwiczenie", tekst)

    def test_blad_odczytu_nie_przerywa_wysylki(self):
        kontrola = self.wyslij(Atrapa())                         # atrapa bez get_workout_by_id
        self.assertIsNone(kontrola[0]["zgodny"])
        self.assertIn("blad", kontrola[0])


class AtrapaWykonanie(AtrapaSila):
    """Aktywność z 07.12 zrobiona ze starego treningu; jedna seria 3 s (podwójne kliknięcie)."""

    def get_activity(self, aid):
        a = super().get_activity(aid)
        a["summaryDTO"]["startTimeLocal"] = "2026-12-07T20:03:13.0"
        return a

    def get_workout_by_id(self, wid):
        return {**self.w, "workoutName": "24.11 Siłownia A", "createdDate": "2026-11-23T18:38:53.0",
                "updatedDate": "2026-11-23T18:38:53.0"}

    def get_scheduled_workouts(self, r, m):
        return {"calendarItems": [{"id": 9, "itemType": "workout", "date": "2026-12-07", "workoutId": 555,
                                   "title": "07.12 Siłownia A"}]}

    def get_activity_exercise_sets(self, aid):
        d = super().get_activity_exercise_sets(aid)
        pierwsza = dict(d["exerciseSets"][0])
        d["exerciseSets"].append({**pierwsza, "repetitionCount": 10, "duration": 3.0})
        return d


class TestWykonanie(BazaMcp):
    def setUp(self):
        super().setUp()
        garmin_io._nowy_klient = AtrapaWykonanie

    def test_podejrzana_seria_w_serie(self):
        _, t = self.narzedzie("serie", activity_id=25324124038)
        d = json.loads(t)
        podejrzane = [x for x in d["serie"] if x.get("podejrzana")]
        self.assertEqual(len(podejrzane), 1)
        self.assertEqual(d["podsumowanie"]["serie_podejrzane"], 1)
        self.assertEqual(d["podsumowanie"]["tonaz_kg"], 900.0)        # 10 x 50 + 8 x 50, bez podejrzanej

    def test_plan_vs_wykonanie_stary_trening_i_podejrzane(self):
        _, t = self.narzedzie("plan_vs_wykonanie", activity_id=25324124038)
        d = json.loads(t)
        self.assertIn("24.11 Siłownia A", d["uwaga_trening"])
        self.assertIn("07.12 Siłownia A", d["uwaga_trening"])
        self.assertIn("starszy trening", d["uwaga_trening"])
        self.assertFalse(d["trening_zrodlowy"]["w_kalendarzu_tego_dnia"])
        self.assertEqual(len(d["serie_podejrzane"]), 1)
        lat = [k for k in d["kroki"] if k["cwiczenie_plan"] and "LAT" in k["cwiczenie_plan"]][0]
        self.assertEqual(lat["serie_wykonane"], 2)


class AtrapaBiblioteka(AtrapaZOdczytem, AtrapaGarmin):
    def __init__(self, *a, **kw):
        dzis = datetime.date.today()
        stara = (dzis - datetime.timedelta(days=20)).isoformat() + "T10:00:00.0"
        nowa = dzis.isoformat() + "T10:00:00.0"
        sila = {"sportTypeKey": "strength_training"}
        AtrapaGarmin.__init__(self, *a, **kw)
        self.zapisane, self.psuj = {}, None
        self.istniejace = [
            {"workoutId": 1, "workoutName": "24.11 Siłownia A", "sportType": sila, "updatedDate": stara},
            {"workoutId": 2, "workoutName": "Siłownia w kalendarzu", "sportType": sila, "updatedDate": stara},
            {"workoutId": 3, "workoutName": "Nowa siłownia", "sportType": sila, "updatedDate": nowa},
            {"workoutId": 4, "workoutName": "Stary bieg", "sportType": {"sportTypeKey": "running"},
             "updatedDate": stara}]
        self.kalendarz = {(dzis.year, dzis.month): [{"date": dzis.isoformat(), "workoutId": 2, "itemType": "workout"}]}


class TestSprzatanie(BazaMcp):
    def setUp(self):
        super().setUp()
        garmin_io._nowy_klient = AtrapaBiblioteka

    def test_stare_treningi(self):
        _, t = self.narzedzie("stare_treningi")
        d = json.loads(t)
        self.assertEqual([x["workout_id"] for x in d["kandydaci"]], [1])
        self.assertEqual(d["pominiete_bo_w_kalendarzu"], 1)
        _, t = self.narzedzie("stare_treningi", sport="wszystkie")
        self.assertEqual(sorted(x["workout_id"] for x in json.loads(t)["kandydaci"]), [1, 4])

    def test_usun_treningi_omija_zaplanowane(self):
        _, t = self.narzedzie("usun_treningi", workout_ids=[1, "2"])
        d = json.loads(t)
        self.assertEqual(d["usuniete"], [1])
        self.assertEqual(d["pominiete"][0]["workout_id"], 2)
        self.assertEqual(mcp_serwer._klient.wywolania, [("delete", "1")])
        w, _ = self.narzedzie("usun_treningi", workout_ids=[])
        self.assertTrue(w["isError"])

    def test_wyslij_plan_zwraca_odczyt_kontrolny(self):
        _, t = self.narzedzie("wyslij_plan", plan=TestOdczytKontrolny.PLAN)
        d = json.loads(t)
        self.assertTrue(d["odczyt_kontrolny_ok"], d)
        self.assertEqual(d["odczyt_kontrolny"][0]["trening"], "Siła K")


if __name__ == "__main__":
    unittest.main()
