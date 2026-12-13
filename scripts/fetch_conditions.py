#!/usr/bin/env python3
"""抓取釣點未來幾天的浪高與風速，存成 data/conditions.json。
另外把每小時的海況累積記錄到 data/history/海況紀錄-YYYYMM.csv（2026-12-12 起）。

只用 Python 內建模組，GitHub Actions 不用另外安裝套件。
要加釣點，就在 SPOTS 裡多加一行；座標請跟網頁的預設釣點（index.html 的 DEFAULT_LOCATIONS）一致。
"""
import csv
import json
import os
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

# 2026-12-12 座標改成跟網頁設定一致（龍洞為灣內位置）
SPOTS = [
    {"id": "longdong", "name": "龍洞", "lat": 25.115, "lon": 121.9185},
    {"id": "longfeng", "name": "龍鳳漁港", "lat": 24.6853, "lon": 120.8287},
    {"id": "keelungyu", "name": "基隆嶼", "lat": 25.1745, "lon": 121.779},
]

FORECAST_DAYS = 5
TZ = "Asia/Taipei"
OUT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "conditions.json")
HISTORY_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "history")
# 每次執行往回補幾天（Open-Meteo past_days）；排程只要沒有連續停超過這個天數，紀錄就不會斷。
HISTORY_PAST_DAYS = 2
HISTORY_HEADER = ["時間", "釣點", "浪高(m)", "湧浪高(m)", "湧浪週期(s)", "浪向(°)", "風速(kt)", "陣風(kt)", "風向(°)"]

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
        "hourly": "wind_speed_10m,wind_gusts_10m,wind_direction_10m,precipitation_probability",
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
            "rain_prob_pct": wh.get("precipitation_probability"),
        },
    }


def fmt(v, digits=1):
    return "--" if v is None else f"{v:.{digits}f}"


def history_path(month):
    """month 例：'202612' → data/history/海況紀錄-202612.csv"""
    return os.path.join(HISTORY_DIR, f"海況紀錄-{month}.csv")


def last_recorded_times():
    """讀最近兩個月的紀錄，回傳 {釣點名稱: 最後一筆時間字串}。"""
    last = {}
    if not os.path.isdir(HISTORY_DIR):
        return last
    files = sorted(f for f in os.listdir(HISTORY_DIR) if f.startswith("海況紀錄-") and f.endswith(".csv"))
    for name in files[-2:]:
        with open(os.path.join(HISTORY_DIR, name), encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                t, spot = row.get("時間"), row.get("釣點")
                if t and spot and (spot not in last or t > last[spot]):
                    last[spot] = t
    return last


def round_or_blank(v, digits=2):
    if v is None:
        return ""
    return int(round(v)) if digits == 0 else round(v, digits)


def pick(arr, idx):
    return None if idx is None or arr is None or idx >= len(arr) else arr[idx]


def update_history(now):
    """補齊每個釣點從「最後一筆」到「現在這個小時」之間的每一小時。"""
    now_key = now.strftime("%Y-%m-%d %H:00")
    last = last_recorded_times()
    spot_order = [s["name"] for s in SPOTS]
    new_rows = []
    for spot in SPOTS:
        common = {"latitude": spot["lat"], "longitude": spot["lon"], "timezone": TZ,
                  "past_days": HISTORY_PAST_DAYS, "forecast_days": 1}
        marine = get_json(MARINE_URL, {**common,
            "hourly": "wave_height,swell_wave_height,swell_wave_period,wave_direction"})["hourly"]
        weather = get_json(WEATHER_URL, {**common, "wind_speed_unit": "kn",
            "hourly": "wind_speed_10m,wind_gusts_10m,wind_direction_10m"})["hourly"]
        wind_index = {t: i for i, t in enumerate(weather["time"])}
        for i, iso in enumerate(marine["time"]):
            key = iso.replace("T", " ")  # 2026-12-12T21:00 → 2026-12-12 21:00
            if key > now_key or key <= last.get(spot["name"], ""):
                continue
            w = wind_index.get(iso)
            new_rows.append([
                key, spot["name"],
                round_or_blank(pick(marine.get("wave_height"), i)),
                round_or_blank(pick(marine.get("swell_wave_height"), i)),
                round_or_blank(pick(marine.get("swell_wave_period"), i), 1),
                round_or_blank(pick(marine.get("wave_direction"), i), 0),
                round_or_blank(pick(weather.get("wind_speed_10m"), w), 1),
                round_or_blank(pick(weather.get("wind_gusts_10m"), w), 1),
                round_or_blank(pick(weather.get("wind_direction_10m"), w), 0),
            ])

    new_rows.sort(key=lambda r: (r[0], spot_order.index(r[1])))
    os.makedirs(HISTORY_DIR, exist_ok=True)
    by_month = defaultdict(list)
    for row in new_rows:
        by_month[row[0][:7].replace("-", "")].append(row)
    for month, rows in by_month.items():
        path = history_path(month)
        is_new = not os.path.exists(path)
        # 新檔加 BOM（utf-8-sig），Excel 直接開才不會亂碼；之後用 utf-8 接在後面。
        with open(path, "a", encoding="utf-8-sig" if is_new else "utf-8", newline="") as f:
            writer = csv.writer(f)
            if is_new:
                writer.writerow(HISTORY_HEADER)
            writer.writerows(rows)
    print(f"累積紀錄新增 {len(new_rows)} 筆（到 {now_key}）")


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
    update_history(now)


if __name__ == "__main__":
    main()
