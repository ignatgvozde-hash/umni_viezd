"""
Автотесты для planner.py (запуск: python -m pytest).
Вместо настоящих сервисов используется FakeSession с заранее заданными ответами,
поэтому тесты не тратят лимиты запросов и работают без интернета.
"""
import asyncio
from datetime import datetime, timedelta, timezone

import planner

MSK = timezone(timedelta(hours=3))


# ── подменная «сессия» вместо aiohttp ─────────────────────────────────────────

class FakeResponse:
    def __init__(self, data):
        self.data = data

    async def json(self):
        return self.data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class FakeSession:
    """Отвечает заранее заданными данными и запоминает, какие адреса запрашивались."""

    def __init__(self, osrm_minutes=40, osrm_km=20, tomtom=None):
        self.urls = []
        self.osrm_minutes = osrm_minutes
        self.osrm_km = osrm_km
        self.tomtom = tomtom  # функция: час выезда (UTC) -> (минут с пробками, минут без пробок)

    def get(self, url, params=None, headers=None):
        self.urls.append(url)
        if "nominatim" in url:
            if params["q"] == "нет такого адреса":
                return FakeResponse([])
            return FakeResponse([{"lat": "55.75", "lon": "37.61", "display_name": params["q"]}])
        if "project-osrm" in url:
            if ";" not in url.split("/driving/")[1]:
                return FakeResponse({"code": "InvalidUrl"})  # настоящий OSRM так отвечает на двоеточие
            return FakeResponse({"routes": [{"distance": self.osrm_km * 1000,
                                             "duration": self.osrm_minutes * 60}]})
        if "tomtom" in url:
            hour = int(params["departAt"][11:13])
            traffic, free = self.tomtom(hour)
            return FakeResponse({"routes": [{"summary": {
                "lengthInMeters": 21000, "travelTimeInSeconds": traffic * 60,
                "noTrafficTravelTimeInSeconds": free * 60}}]})
        if "open-meteo" in url:
            start = datetime(2026, 12, 14, 0, 0)
            times = [(start + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(48)]
            return FakeResponse({"hourly": {"time": times, "weathercode": [0] * 48,
                                            "precipitation": [0.0] * 48, "snowfall": [0.0] * 48}})
        raise AssertionError(f"неожиданный запрос: {url}")

    def post(self, *args, **kwargs):
        raise AssertionError("ORS не должен вызываться без ключа")


def plan(session, arrive_by, now):
    settings = {"fuel_price": 60, "consumption": 8, "currency": "RUB"}
    return asyncio.run(planner.find_best_departure("Дом", "Школа", arrive_by, settings,
                                                   now_local=now, session=session))


# ── формулы ───────────────────────────────────────────────────────────────────

def test_trip_cost():
    # 100 км, 7,5 л/100 км, 55 руб./л = 412,5 руб.
    assert planner.trip_cost_rub(100, 7.5, 55) == 412.5
    # снег увеличивает расход на 12 %
    assert round(planner.trip_cost_rub(100, 7.5, 55, 1.12), 1) == 462.0


def test_congestion_by_hour():
    assert planner.congestion_mult(8) == 1.30    # утренний час пик
    assert planner.congestion_mult(17) == 1.30   # вечерний час пик
    assert planner.congestion_mult(13) == 1.00   # день
    assert planner.congestion_mult(23) == 0.88   # ночь


def test_weather_codes():
    assert planner.weather_from_code(73, 0, 0.5)["label"] == "снег"
    assert planner.weather_from_code(63, 3, 0)["label"] == "дождь"
    assert planner.weather_from_code(0, 0, 0) == {"time": 1.0, "fuel": 1.0, "label": "ясно"}


def test_weather_far_date_has_no_data():
    # раньше для даты за пределами прогноза бралась последняя доступная погода — это была ошибка
    hourly = {"time": ["2026-12-14T00:00", "2026-12-14T01:00"], "weathercode": [73, 73],
              "precipitation": [0, 0], "snowfall": [1, 1]}
    far = datetime(2026, 12, 25, 8, 0, tzinfo=timezone.utc)
    assert planner.weather_for(hourly, far)["label"] == "нет данных"
    near = datetime(2026, 12, 14, 1, 10, tzinfo=timezone.utc)
    assert planner.weather_for(hourly, near)["label"] == "снег"


# ── варианты выезда ───────────────────────────────────────────────────────────

def test_departure_slots_step_30_min():
    now = datetime(2026, 12, 14, 5, 0, tzinfo=MSK)
    arrive_by = datetime(2026, 12, 14, 9, 0, tzinfo=MSK)
    slots = planner.departure_slots(now, arrive_by, free_min=40)
    # самый поздний выезд без пробок — 8:20, перебор начинается на 2 часа раньше (6:20 → 6:30)
    assert [s.strftime("%H:%M") for s in slots] == ["06:30", "07:00", "07:30", "08:00"]


def test_departure_slots_not_in_past():
    now = datetime(2026, 12, 14, 7, 45, tzinfo=MSK)
    arrive_by = datetime(2026, 12, 14, 9, 0, tzinfo=MSK)
    slots = planner.departure_slots(now, arrive_by, free_min=40)
    assert [s.strftime("%H:%M") for s in slots] == ["08:00"]


def test_no_double_traffic_with_tomtom():
    # TomTom уже учёл пробки: коэффициент часа пик (1,3) не должен умножаться ещё раз
    depart = datetime(2026, 12, 14, 8, 0, tzinfo=MSK)
    route = {"distance_km": 20, "free_min": 40, "time_min": 60, "source": "TomTom", "has_traffic": True}
    c = planner.make_candidate(depart, route, planner.NO_WEATHER,
                               depart + timedelta(hours=2), 8, 60, "RUB")
    assert c["time_min"] == 60


def test_fallback_traffic_applied_once():
    depart = datetime(2026, 12, 14, 8, 0, tzinfo=MSK)
    route = {"distance_km": 20, "free_min": 40, "time_min": 40, "source": "OSRM", "has_traffic": False}
    c = planner.make_candidate(depart, route, planner.NO_WEATHER,
                               depart + timedelta(hours=2), 8, 60, "RUB")
    assert c["time_min"] == 52  # 40 × 1,3


def test_late_flag():
    depart = datetime(2026, 12, 14, 8, 0, tzinfo=MSK)
    route = {"distance_km": 20, "free_min": 40, "time_min": 40, "source": "OSRM", "has_traffic": False}
    c = planner.make_candidate(depart, route, planner.NO_WEATHER,
                               datetime(2026, 12, 14, 8, 45, tzinfo=MSK), 8, 60, "RUB")
    assert c["late"] is True and c["late_min"] == 7  # приедем в 8:52 вместо 8:45


def test_choose_best_skips_late():
    fast_but_late = {"score": 10, "late": True, "late_min": 5}
    slow_on_time = {"score": 30, "late": False, "late_min": 0}
    best, _ = planner.choose_best([fast_but_late, slow_on_time])
    assert best is slow_on_time


def test_choose_best_when_all_late():
    a = {"score": 10, "late": True, "late_min": 15}
    b = {"score": 30, "late": True, "late_min": 3}
    best, _ = planner.choose_best([a, b])
    assert best is b


# ── полный расчёт с подменёнными сервисами ───────────────────────────────────

def test_osrm_url_uses_semicolon(monkeypatch):
    monkeypatch.setattr(planner, "ORS_API_KEY", "")
    monkeypatch.setattr(planner, "TOMTOM_API_KEY", "")
    s = FakeSession()
    res = plan(s, datetime(2026, 12, 14, 12, 0, tzinfo=MSK), datetime(2026, 12, 14, 6, 0, tzinfo=MSK))
    osrm = [u for u in s.urls if "project-osrm" in u]
    assert osrm and ";" in osrm[0]
    assert res["best"]["traffic_source"] == "OSRM"
    assert res["best"]["distance_km"] == 20


def test_full_plan_never_recommends_late(monkeypatch):
    monkeypatch.setattr(planner, "ORS_API_KEY", "")
    monkeypatch.setattr(planner, "TOMTOM_API_KEY", "")
    arrive_by = datetime(2026, 12, 14, 9, 0, tzinfo=MSK)
    res = plan(FakeSession(osrm_minutes=40), arrive_by, datetime(2026, 12, 14, 5, 0, tzinfo=MSK))
    best = res["best"]
    assert best["late"] is False
    assert datetime.fromisoformat(best["depart_iso"]) + timedelta(minutes=best["time_min"]) <= arrive_by
    assert len(res["top3"]) <= 3 and all(not c["late"] for c in res["top3"])


def test_tomtom_prediction_changes_choice(monkeypatch):
    monkeypatch.setattr(planner, "ORS_API_KEY", "")
    monkeypatch.setattr(planner, "TOMTOM_API_KEY", "test-key")

    def tomtom(hour_utc):
        # 7:00 и позже по Москве (4:00 UTC) — сильные пробки, раньше — свободно
        return (75, 40) if hour_utc >= 4 else (42, 40)

    arrive_by = datetime(2026, 12, 14, 9, 0, tzinfo=MSK)
    res = plan(FakeSession(tomtom=tomtom), arrive_by, datetime(2026, 12, 14, 5, 0, tzinfo=MSK))
    assert res["best"]["traffic_source"] == "TomTom"
    assert res["best"]["depart"] == "06:30"   # выгоднее выехать до пробок
    late = [c for c in res["all"] if c["late"]]
    assert late  # выезд в 8:00 с пробками (75 мин) не успевает к 9:00


def test_unknown_address(monkeypatch):
    monkeypatch.setattr(planner, "TOMTOM_API_KEY", "")
    try:
        asyncio.run(planner.find_best_departure("нет такого адреса", "Школа",
                                                datetime(2026, 12, 14, 9, 0, tzinfo=MSK),
                                                {}, now_local=datetime(2026, 12, 14, 5, 0, tzinfo=MSK),
                                                session=FakeSession()))
        assert False, "должна быть ошибка"
    except ValueError as e:
        assert "адрес" in str(e)
