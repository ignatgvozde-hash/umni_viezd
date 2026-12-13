#!/usr/bin/env python3
"""
Умный выезд — веб-сервер (FastAPI).
Принимает запросы от сайта, хранит историю, избранное и настройки в SQLite.
Сам расчёт времени выезда находится в planner.py.
Запуск: python server.py
"""

import os
import sqlite3
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Optional, Dict

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()

# ── CONFIG ──────────────────────────────────────────────────────────────────

from planner import (find_best_departure, RATES, CURRENCY_SYMBOLS,
                     DEFAULT_FUEL_PRICE, DEFAULT_CONSUMPTION)

DB_PATH             = os.getenv("DB_PATH", "./bot.db")

logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
log = logging.getLogger("server")

# ── DATABASE ─────────────────────────────────────────────────────────────────

def db_conn():
    return sqlite3.connect(DB_PATH)

def db_init():
    with db_conn() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS history (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            origin      TEXT NOT NULL,
            destination TEXT NOT NULL,
            arrive_by   TEXT,
            best_depart TEXT,
            best_min    INTEGER,
            distance_km REAL,
            cost_rub    REAL,
            weather     TEXT,
            created_at  TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS favorites (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            origin      TEXT NOT NULL,
            destination TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """)

def db_add_history(origin, destination, arrive_by, best_depart, best_min, distance_km, cost_rub, weather):
    with db_conn() as con:
        con.execute(
            "INSERT INTO history(origin,destination,arrive_by,best_depart,best_min,distance_km,cost_rub,weather) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (origin, destination, arrive_by, best_depart, best_min, distance_km, cost_rub, weather),
        )

def db_get_history(limit=50) -> list:
    with db_conn() as con:
        rows = con.execute(
            "SELECT id,origin,destination,arrive_by,best_depart,best_min,distance_km,cost_rub,weather,created_at "
            "FROM history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(zip(
        ["id","origin","destination","arrive_by","best_depart","best_min","distance_km","cost_rub","weather","created_at"], r
    )) for r in rows]

def db_add_favorite(name, origin, destination):
    with db_conn() as con:
        con.execute("INSERT INTO favorites(name,origin,destination) VALUES(?,?,?)", (name, origin, destination))

def db_get_favorites() -> list:
    with db_conn() as con:
        rows = con.execute("SELECT id,name,origin,destination FROM favorites").fetchall()
    return [{"id": r[0], "name": r[1], "origin": r[2], "destination": r[3]} for r in rows]

def db_delete_favorite(fav_id: int):
    with db_conn() as con:
        con.execute("DELETE FROM favorites WHERE id=?", (fav_id,))

_SETTINGS_DEFAULTS = {
    "fuel_price":    str(DEFAULT_FUEL_PRICE),
    "consumption":   str(DEFAULT_CONSUMPTION),
    "currency":      "RUB",
    "timezone":      "3",        # UTC-смещение в часах; 3 = UTC+3 (Москва)
    "theme":         "light",
    "color":         "blue",
    "vehicle_mode":  "preset",
    "vehicle_type":  "sedan",
}

def _parse_tz(tz_str: str):
    """Разбирает часовой пояс: float-строка '3' / '-5' / '5.5' → datetime.timezone.
    Для обратной совместимости пробует ZoneInfo-fallback (старые IANA-значения)."""
    try:
        offset = float(tz_str)
        return timezone(timedelta(hours=offset))
    except (ValueError, TypeError):
        try:
            zi = ZoneInfo(tz_str)
            now_utc = datetime.now(timezone.utc)
            secs = zi.utcoffset(now_utc).total_seconds()
            return timezone(timedelta(seconds=secs))
        except Exception:
            return timezone(timedelta(hours=3))  # UTC+3 по умолчанию

def db_get_settings() -> Dict[str, str]:
    with db_conn() as con:
        rows = con.execute("SELECT key, value FROM settings").fetchall()
    stored = {k: v for k, v in rows}
    return {k: stored.get(k, v) for k, v in _SETTINGS_DEFAULTS.items()}

def db_save_settings(data: Dict[str, str]):
    with db_conn() as con:
        for k, v in data.items():
            con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?,?)", (k, v))

# ── FASTAPI APP ──────────────────────────────────────────────────────────────

app = FastAPI(title="Умный выезд")
db_init()  # создаём таблицы при любом способе запуска (python server.py или uvicorn)

# ── Pydantic models ──

class PlanRequest(BaseModel):
    origin: str
    destination: str
    arrive_by: str          # "HH:MM" в локальном времени
    arrive_by_date: Optional[str] = None  # "YYYY-MM-DD", по умолчанию сегодня

class FavoriteCreate(BaseModel):
    name: str
    origin: str
    destination: str

class SettingsModel(BaseModel):
    fuel_price:   float = 55.0
    consumption:  float = 7.5
    currency:     str   = "RUB"
    timezone:     str   = "3"      # UTC-смещение как строка-float
    theme:        str   = "light"
    color:        str   = "blue"
    vehicle_mode: str   = "preset"
    vehicle_type: str   = "sedan"

# ── API routes ──

@app.get("/api/settings")
def api_get_settings():
    raw = db_get_settings()
    return {
        "fuel_price":   float(raw["fuel_price"]),
        "consumption":  float(raw["consumption"]),
        "currency":     raw["currency"],
        "timezone":     raw["timezone"],
        "theme":        raw["theme"],
        "color":        raw["color"],
        "vehicle_mode": raw["vehicle_mode"],
        "vehicle_type": raw["vehicle_type"],
        "rates": {k: v for k, v in RATES.items() if k != "RUB"},
    }

@app.post("/api/settings")
def api_save_settings(s: SettingsModel):
    try:
        offset = float(s.timezone)
        if not -12 <= offset <= 14:
            raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(400, "Часовой пояс должен быть числом от -12 до +14")
    if s.currency.upper() not in CURRENCY_SYMBOLS:
        raise HTTPException(400, f"Поддерживаемые валюты: {', '.join(CURRENCY_SYMBOLS)}")
    if s.theme not in ("light", "dark"):
        raise HTTPException(400, "theme должен быть light или dark")
    db_save_settings({
        "fuel_price":   str(s.fuel_price),
        "consumption":  str(s.consumption),
        "currency":     s.currency.upper(),
        "timezone":     s.timezone,
        "theme":        s.theme,
        "color":        s.color,
        "vehicle_mode": s.vehicle_mode,
        "vehicle_type": s.vehicle_type,
    })
    return {"ok": True}

@app.post("/api/plan")
async def api_plan(req: PlanRequest):
    settings  = db_get_settings()
    tz_obj    = _parse_tz(settings["timezone"])
    now_local = datetime.now(tz_obj)

    date_str = req.arrive_by_date or now_local.strftime("%Y-%m-%d")
    try:
        arrive_by_local = datetime.strptime(f"{date_str} {req.arrive_by}", "%Y-%m-%d %H:%M").replace(tzinfo=tz_obj)
    except ValueError:
        raise HTTPException(400, "Неверный формат времени. Ожидается HH:MM")

    if arrive_by_local < now_local:
        arrive_by_local += timedelta(days=1)

    try:
        result = await find_best_departure(req.origin, req.destination, arrive_by_local,
                                           settings=settings, now_local=now_local)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        log.error(f"Plan error: {e}", exc_info=True)
        raise HTTPException(500, "Ошибка расчёта. Проверьте подключение к интернету.")

    best = result["best"]
    db_add_history(
        req.origin, req.destination, req.arrive_by,
        best["depart"], best["time_min"], best["distance_km"],
        best["cost_rub"], best["weather"],
    )
    return result


@app.get("/api/history")
def api_history():
    return db_get_history()


@app.post("/api/favorites")
def api_add_favorite(fav: FavoriteCreate):
    db_add_favorite(fav.name, fav.origin, fav.destination)
    return {"ok": True}


@app.get("/api/favorites")
def api_get_favorites():
    return db_get_favorites()


@app.delete("/api/favorites/{fav_id}")
def api_delete_favorite(fav_id: int):
    db_delete_favorite(fav_id)
    return {"ok": True}


# ── Static files & SPA ──

app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/")
def root():
    return FileResponse("static/index.html")


# ── Entry point ──

if __name__ == "__main__":
    import uvicorn
    host = os.getenv("HOST", "127.0.0.1")   # на сервере указать HOST=0.0.0.0 в .env
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("server:app", host=host, port=port, reload=False)
