"""
Умный выезд — логика расчёта (без веб-сервера).

Здесь находятся: поиск адреса, построение маршрута, погода, коэффициенты
загруженности и выбор лучшего времени выезда. server.py только принимает
запросы от сайта и вызывает функции из этого файла. Благодаря такому
разделению логику можно проверять автотестами без запуска сайта.
"""

import os
import math
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Tuple, Dict

import aiohttp
from dotenv import load_dotenv

load_dotenv()

# ── НАСТРОЙКИ ────────────────────────────────────────────────────────────────

ORS_API_KEY         = os.getenv("ORS_API_KEY", "")
OSRM_URL            = os.getenv("OSRM_URL", "https://router.project-osrm.org/route/v1/driving")
TOMTOM_API_KEY      = os.getenv("TOMTOM_API_KEY", "")
OPENWEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY", "")
DEFAULT_FUEL_PRICE  = float(os.getenv("FUEL_PRICE_RUB_PER_L", "55.0"))
DEFAULT_CONSUMPTION = float(os.getenv("CONSUMPTION_L_PER_100KM", "7.5"))

STEP_MIN        = 30    # шаг перебора времени выезда, минут
WINDOW_BEFORE_H = 2     # насколько раньше самого позднего выезда начинаем перебор, часов
FREE_SPEED_KMH  = 50    # средняя скорость без пробок для примерного расчёта
WEIGHT_TIME     = 0.7   # вес времени в общей оценке
WEIGHT_COST     = 0.3   # вес стоимости в общей оценке

log = logging.getLogger("planner")


# ── ВАЛЮТА ───────────────────────────────────────────────────────────────────

# Курсы (сколько рублей стоит 1 единица валюты)
RATES: Dict[str, float] = {
    "RUB": 1.0,
    "EUR": float(os.getenv("EUR_TO_RUB", "100.0")),
    "USD": float(os.getenv("EUR_TO_RUB", "100.0")) / float(os.getenv("EUR_TO_USD", "1.1")),
}
CURRENCY_SYMBOLS = {"RUB": "₽", "EUR": "€", "USD": "$"}


def format_cost(amount_rub: float, currency: str) -> str:
    cur = currency.upper()
    value = amount_rub / RATES.get(cur, 1.0)
    symbol = CURRENCY_SYMBOLS.get(cur, cur)
    if cur == "RUB":
        return f"{value:.0f} {symbol}"
    return f"{symbol}{value:.2f}"


# ── ФОРМУЛЫ ──────────────────────────────────────────────────────────────────

def haversine_km(lat1, lon1, lat2, lon2) -> float:
    """Расстояние по прямой между двумя точками на Земле, км."""
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(a))


def trip_cost_rub(distance_km: float, consumption: float, fuel_price: float, fuel_mult: float = 1.0) -> float:
    """Стоимость = км / 100 × расход (л/100 км) × цена (руб./л) × поправка на погоду."""
    return distance_km / 100 * consumption * fuel_price * fuel_mult


def score(time_min: float, cost_rub: float) -> float:
    """Общая оценка варианта: чем меньше, тем лучше. Время — 70 %, стоимость — 30 %."""
    return WEIGHT_TIME * time_min + WEIGHT_COST * (cost_rub / 10.0)


def congestion_mult(hour: int) -> float:
    """Запасной коэффициент загруженности по часу выезда (если нет прогноза TomTom)."""
    if 7 <= hour < 10 or 16 <= hour < 19:
        return 1.30
    if hour >= 22 or hour < 6:
        return 0.88
    return 1.00


def congestion_label(mult: float) -> str:
    if mult >= 1.25:
        return "пробки (час пик)"
    if mult <= 0.90:
        return "свободно (ночь)"
    return "умеренно"


def traffic_label(free_min: int, traffic_min: int) -> str:
    """Подпись загруженности по прогнозу TomTom: на сколько поездка дольше, чем без пробок."""
    if free_min <= 0:
        return "нет данных"
    delay = traffic_min / free_min
    if delay >= 1.25:
        return "пробки"
    if delay >= 1.08:
        return "умеренно"
    return "свободно"


def weather_from_code(code: int, rain: float, snow: float) -> Dict:
    """Переводит код погоды (WMO) в поправки ко времени и расходу топлива."""
    if code in (71, 73, 75, 77, 85, 86) or snow > 0:
        return {"time": 1.25, "fuel": 1.12, "label": "снег"}
    if code in (61, 63, 65, 67, 80, 81, 82) or rain > 2:
        return {"time": 1.12, "fuel": 1.08, "label": "дождь"}
    if code in (51, 53, 55, 56, 57) or 0 < rain <= 2:
        return {"time": 1.08, "fuel": 1.05, "label": "морось"}
    if code in (95, 96, 99):
        return {"time": 1.15, "fuel": 1.10, "label": "гроза"}
    if code in (45, 48):
        return {"time": 1.10, "fuel": 1.05, "label": "туман"}
    if code == 0:
        return {"time": 1.0, "fuel": 1.0, "label": "ясно"}
    return {"time": 1.0, "fuel": 1.0, "label": "облачно"}


NO_WEATHER = {"time": 1.0, "fuel": 1.0, "label": "нет данных"}


def pick_hour(times: List[str], when_utc: datetime) -> Optional[int]:
    """Находит в почасовом прогнозе час, ближайший к нужному моменту.
    Если ближайший час дальше чем на 1 час (прогноза на эту дату нет) — None."""
    target = when_utc.replace(minute=0, second=0, microsecond=0)
    best_i, best_diff = None, None
    for i, t_str in enumerate(times):
        t = datetime.fromisoformat(t_str).replace(tzinfo=timezone.utc)
        diff = abs((t - target).total_seconds())
        if best_diff is None or diff < best_diff:
            best_i, best_diff = i, diff
    if best_diff is None or best_diff > 3600:
        return None
    return best_i


# ── ВНЕШНИЕ СЕРВИСЫ ──────────────────────────────────────────────────────────

async def geocode(session, query: str) -> Optional[Tuple[float, float, str]]:
    """Координаты по адресу (Nominatim / OpenStreetMap)."""
    url = "https://nominatim.openstreetmap.org/search"
    params = {"q": query, "format": "json", "limit": 1}
    async with session.get(url, params=params, headers={"User-Agent": "smart-depart-school-project"}) as r:
        data = await r.json()
    if data:
        it = data[0]
        return float(it["lat"]), float(it["lon"]), it.get("display_name", query)
    return None


async def route_tomtom(session, o_lat, o_lon, d_lat, d_lon, depart_utc: datetime) -> Optional[Dict]:
    """TomTom: прогноз времени в пути с пробками для заданного времени выезда."""
    if not TOMTOM_API_KEY:
        return None
    try:
        url = f"https://api.tomtom.com/routing/1/calculateRoute/{o_lat},{o_lon}:{d_lat},{d_lon}/json"
        params = {
            "key": TOMTOM_API_KEY,
            "traffic": "true",
            "travelMode": "car",
            "departAt": depart_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "computeTravelTimeFor": "all",   # чтобы получить и время без пробок
        }
        async with session.get(url, params=params) as r:
            data = await r.json()
        s = data["routes"][0]["summary"]
        traffic_min = round(s["travelTimeInSeconds"] / 60)
        free_min = round(s.get("noTrafficTravelTimeInSeconds", s["travelTimeInSeconds"]) / 60)
        return {"distance_km": s["lengthInMeters"] / 1000, "free_min": free_min,
                "time_min": traffic_min, "source": "TomTom", "has_traffic": True}
    except Exception as e:
        log.warning(f"TomTom failed: {e}")
        return None


async def route_free(session, o_lat, o_lon, d_lat, d_lon) -> Dict:
    """Маршрут без учёта пробок: OpenRouteService → OSRM → примерный расчёт."""
    if ORS_API_KEY:
        try:
            url = "https://api.openrouteservice.org/v2/directions/driving-car"
            body = {"coordinates": [[o_lon, o_lat], [d_lon, d_lat]], "instructions": False}
            async with session.post(url, json=body, headers={"Authorization": ORS_API_KEY}) as r:
                data = await r.json()
            seg = data["features"][0]["properties"]["segments"][0]
            m = round(seg["duration"] / 60)
            return {"distance_km": seg["distance"] / 1000, "free_min": m, "time_min": m,
                    "source": "OpenRouteService", "has_traffic": False}
        except Exception as e:
            log.warning(f"ORS failed: {e}")

    try:
        # OSRM: точки разделяются точкой с запятой (раньше здесь было двоеточие — это была ошибка)
        url = f"{OSRM_URL}/{o_lon},{o_lat};{d_lon},{d_lat}"
        async with session.get(url, params={"overview": "false"}) as r:
            data = await r.json()
        route = data["routes"][0]
        m = round(route["duration"] / 60)
        return {"distance_km": route["distance"] / 1000, "free_min": m, "time_min": m,
                "source": "OSRM", "has_traffic": False}
    except Exception as e:
        log.warning(f"OSRM failed: {e}")

    # Примерный расчёт: расстояние по прямой × 1,25 и постоянная скорость без пробок.
    # Пробки здесь НЕ учитываются: их добавит коэффициент по часу (иначе был бы двойной учёт).
    dist = haversine_km(o_lat, o_lon, d_lat, d_lon) * 1.25
    m = max(5, round(dist / FREE_SPEED_KMH * 60))
    return {"distance_km": dist, "free_min": m, "time_min": m,
            "source": "примерный расчёт", "has_traffic": False}


async def get_weather_hourly(session, lat, lon) -> Optional[Dict]:
    """Почасовой прогноз Open-Meteo на 16 дней (бесплатно, без ключа). Загружается один раз."""
    try:
        url = "https://api.open-meteo.com/v1/forecast"
        params = {"latitude": lat, "longitude": lon,
                  "hourly": "weathercode,precipitation,snowfall",
                  "forecast_days": 16, "timezone": "UTC"}
        async with session.get(url, params=params) as r:
            data = await r.json()
        return data.get("hourly")
    except Exception as e:
        log.warning(f"Open-Meteo failed: {e}")
        return None


def weather_for(hourly: Optional[Dict], when_utc: datetime) -> Dict:
    """Поправка на погоду для конкретного момента выезда."""
    if not hourly:
        return NO_WEATHER
    i = pick_hour(hourly.get("time", []), when_utc)
    if i is None:
        return NO_WEATHER
    code = (hourly.get("weathercode") or [0])[i] or 0
    rain = (hourly.get("precipitation") or [0.0])[i] or 0.0
    snow = (hourly.get("snowfall") or [0.0])[i] or 0.0
    return weather_from_code(code, rain, snow)


# ── ПЕРЕБОР ВАРИАНТОВ ────────────────────────────────────────────────────────

def departure_slots(now_local: datetime, arrive_by: datetime, free_min: int) -> List[datetime]:
    """Список вариантов выезда с шагом 30 минут.
    Самый поздний — когда без пробок ещё успеваем, самый ранний — на 2 часа раньше (но не раньше «сейчас»)."""
    latest = arrive_by - timedelta(minutes=free_min)
    earliest = max(now_local, latest - timedelta(hours=WINDOW_BEFORE_H))
    cursor = earliest.replace(second=0, microsecond=0)
    # округляем вверх до ближайших :00 или :30
    extra = cursor.minute % STEP_MIN
    if extra:
        cursor += timedelta(minutes=STEP_MIN - extra)
    slots = []
    while cursor <= latest:
        slots.append(cursor)
        cursor += timedelta(minutes=STEP_MIN)
    return slots


def make_candidate(depart: datetime, route: Dict, weather: Dict, arrive_by: datetime,
                   consumption: float, fuel_price: float, currency: str) -> Dict:
    """Считает время, стоимость и оценку для одного варианта выезда."""
    if route["has_traffic"]:
        # TomTom уже учёл пробки для этого времени выезда — коэффициент по часу не нужен
        traffic_mult = route["time_min"] / max(route["free_min"], 1)
        time_min = round(route["time_min"] * weather["time"])
        congestion = traffic_label(route["free_min"], route["time_min"])
    else:
        traffic_mult = congestion_mult(depart.hour)
        time_min = round(route["free_min"] * traffic_mult * weather["time"])
        congestion = congestion_label(traffic_mult)

    cost = trip_cost_rub(route["distance_km"], consumption, fuel_price, weather["fuel"])
    arrive = depart + timedelta(minutes=time_min)
    late_min = max(0, round((arrive - arrive_by).total_seconds() / 60))

    return {
        "depart": depart.strftime("%H:%M"),
        "depart_iso": depart.isoformat(),
        "arrive_predicted": arrive.strftime("%H:%M"),
        "time_min": time_min,
        "distance_km": round(route["distance_km"], 1),
        "cost_rub": round(cost),
        "cost_display": format_cost(cost, currency),
        "currency": currency,
        "weather": weather["label"],
        "congestion": congestion,
        "congestion_mult": round(traffic_mult, 2),
        "traffic_source": route["source"],
        "late": late_min > 0,
        "late_min": late_min,
        "score": round(score(time_min, cost), 2),
    }


def choose_best(candidates: List[Dict]) -> Tuple[Dict, List[Dict]]:
    """Отбрасывает варианты с опозданием и выбирает лучший по оценке.
    Если опаздывают все — выбирает вариант с самым маленьким опозданием."""
    on_time = [c for c in candidates if not c["late"]]
    if on_time:
        ranked = sorted(on_time, key=lambda c: c["score"])
    else:
        ranked = sorted(candidates, key=lambda c: (c["late_min"], c["score"]))
    return ranked[0], ranked[:3]


async def find_best_departure(origin: str, destination: str, arrive_by_local: datetime,
                              settings: Dict, now_local: Optional[datetime] = None,
                              session=None) -> Dict:
    """Главная функция: находит лучшее время выезда, чтобы приехать к arrive_by_local."""
    fuel_price  = float(settings.get("fuel_price", DEFAULT_FUEL_PRICE))
    consumption = float(settings.get("consumption", DEFAULT_CONSUMPTION))
    currency    = settings.get("currency", "RUB")
    if now_local is None:
        now_local = datetime.now(arrive_by_local.tzinfo)

    own_session = session is None
    if own_session:
        session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20))
    try:
        geo_o = await geocode(session, origin)
        geo_d = await geocode(session, destination)
        if not geo_o or not geo_d:
            raise ValueError("Не удалось определить адрес. Уточните название.")
        o_lat, o_lon, o_label = geo_o
        d_lat, d_lon, d_label = geo_d

        # Маршрут без пробок — нужен, чтобы понять, когда выезжать самое позднее
        base = await route_free(session, o_lat, o_lon, d_lat, d_lon)
        slots = departure_slots(now_local, arrive_by_local, base["free_min"])
        if not slots:
            # Даже без пробок уже не успеть — показываем ближайшие варианты, начиная с «сейчас»
            start = now_local + timedelta(minutes=STEP_MIN - now_local.minute % STEP_MIN)
            slots = [start + timedelta(minutes=STEP_MIN * k) for k in range(3)]

        hourly = await get_weather_hourly(session, o_lat, o_lon)

        candidates = []
        for depart in slots:
            depart_utc = depart.astimezone(timezone.utc)
            route = await route_tomtom(session, o_lat, o_lon, d_lat, d_lon, depart_utc) or base
            weather = weather_for(hourly, depart_utc)
            candidates.append(make_candidate(depart, route, weather, arrive_by_local,
                                             consumption, fuel_price, currency))
    finally:
        if own_session:
            await session.close()

    best, top3 = choose_best(candidates)
    return {
        "origin_label": o_label,
        "destination_label": d_label,
        "best": best,
        "top3": top3,
        "all": candidates,
        "explanation": build_explanation(best, base, arrive_by_local),
    }


def build_explanation(best: Dict, base: Dict, arrive_by: datetime) -> List[str]:
    lines = [f"Маршрут: ~{base['distance_km']:.1f} км, ~{base['free_min']} мин без пробок и погоды."]
    lines.append(f"Нужно быть на месте к {arrive_by.strftime('%H:%M')}.")

    if best["late"]:
        lines.append(f"Успеть уже не получится: даже лучший вариант опоздает примерно на {best['late_min']} мин.")

    if best["traffic_source"] == "TomTom":
        lines.append(f"Пробки по прогнозу TomTom на {best['depart']}: {best['congestion']}.")
    else:
        m = best["congestion_mult"]
        if m > 1.1:
            lines.append(f"В {best['depart']} — час пик, время в пути увеличено на {round((m - 1) * 100)} %.")
        elif m < 0.95:
            lines.append(f"В {best['depart']} — почти нет пробок, это выгодное время.")
        else:
            lines.append(f"В {best['depart']} движение умеренное.")

    w = best["weather"]
    if w == "снег":
        lines.append("Погода: снег — +25 % ко времени и +12 % к расходу топлива.")
    elif w == "дождь":
        lines.append("Погода: дождь — +12 % ко времени.")
    elif w not in ("нет данных", "ясно", "облачно"):
        lines.append(f"Погода: {w}.")

    lines.append(f"Итог: {best['time_min']} мин в пути, прибытие ~{best['arrive_predicted']}, "
                 f"топливо {best['cost_display']}.")
    return lines
