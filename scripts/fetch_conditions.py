#!/usr/bin/env python3
"""抓取釣點未來幾天的浪高與風速，存成 data/conditions.json。

只用 Python 內建模組，GitHub Actions 不用另外安裝套件。
要加釣點，就在 SPOTS 裡多加一行。
"""
import json
import os
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

SPOTS = [
    {"id": "longdong", "name": "龍洞", "lat": 25.110, "lon": 121.920},
    {"id": "longfeng", "name": "龍鳳漁港", "lat": 24.705, "lon": 120.840},
    {"id": "keelungyu", "name": "基隆嶼", "lat": 25.191, "lon": 121.780},
]

FORECAST_DAYS = 5
TZ = "Asia/Taipei"
OUT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "conditions.json")

MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"


def get_json(url, params):
    full = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(full, headers={"User-Agent": "fishing-conditions-bot"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def daily_max(times, values):
    """把逐小時資料依日期取最大值。"""
    out = defaultdict(lambda: None)
    for t, v in zip(times, values or []):
        if v is None:
            continue
        day = t[:10]
        if out[day] is None or v > out[day]:
            out[day] = v
    return out


def fetch_spot(spot):
    marine = get_json(MARINE_URL, {
        "latitude": spot["lat"],
        "longitude": spot["lon"],
        "hourly": "wave_height,swell_wave_height,swell_wave_period,wave_direction",
        "timezone": TZ,
        "forecast_days": FORECAST_DAYS,
    })
    weather = get_json(WEATHER_URL, {
        "latitude": spot["lat"],
        "longitude": spot["lon"],
        "hourly": "wind_speed_10m,wind_gusts_10m,wind_direction_10m",
        "wind_speed_unit": "kn",
        "timezone": TZ,
        "forecast_days": FORECAST_DAYS,
    })

    mh, wh = marine["hourly"], weather["hourly"]
    wave = daily_max(mh["time"], mh.get("wave_height"))
    swell = daily_max(mh["time"], mh.get("swell_wave_height"))
    period = daily_max(mh["time"], mh.get("swell_wave_period"))
    wind = daily_max(wh["time"], wh.get("wind_speed_10m"))
    gust = daily_max(wh["time"], wh.get("wind_gusts_10m"))

    days = sorted({t[:10] for t in mh["time"]})
    daily = []
    for d in days:
        daily.append({
            "date": d,
            "max_wave_m": wave[d],
            "max_swell_m": swell[d],
            "max_swell_period_s": period[d],
            "max_wind_kt": wind[d],
            "max_gust_kt": gust[d],
        })

    # 一句話摘要，方便語音直接念
    lines = []
    for x in daily:
        lines.append(
            f"{x['date'][5:]} 浪高最高 {fmt(x['max_wave_m'])} 公尺，"
            f"涌浪 {fmt(x['max_swell_m'])} 公尺、週期 {fmt(x['max_swell_period_s'], 0)} 秒，"
            f"風速最高 {fmt(x['max_wind_kt'], 0)} 節、陣風 {fmt(x['max_gust_kt'], 0)} 節"
        )

    return {
        "id": spot["id"],
        "name": spot["name"],
        "lat": spot["lat"],
        "lon": spot["lon"],
        "daily": daily,
        "summary": f"{spot['name']}：" + "；".join(lines) + "。",
        "hourly": {
            "time": mh["time"],
            "wave_height_m": mh.get("wave_height"),
            "swell_wave_height_m": mh.get("swell_wave_height"),
            "swell_wave_period_s": mh.get("swell_wave_period"),
            "wave_direction_deg": mh.get("wave_direction"),
            "wind_time": wh["time"],
            "wind_speed_kt": wh.get("wind_speed_10m"),
            "wind_gust_kt": wh.get("wind_gusts_10m"),
            "wind_direction_deg": wh.get("wind_direction_10m"),
        },
    }


def fmt(v, digits=1):
    return "--" if v is None else f"{v:.{digits}f}"


def main():
    now = datetime.now(timezone(timedelta(hours=8)))
    result = {
        "updated_at": now.isoformat(timespec="minutes"),
        "source": "Open-Meteo Marine API + Forecast API（模式資料，僅供參考，不取代官方警報）",
        "spots": [fetch_spot(s) for s in SPOTS],
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    for s in result["spots"]:
        print(s["summary"])


if __name__ == "__main__":
    main()
