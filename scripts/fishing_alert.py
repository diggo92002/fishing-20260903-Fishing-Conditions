#!/usr/bin/env python3
"""每天晚上的出海提醒：讀 data/conditions.json，符合條件就用 Telegram 推播。

條件（看今天起 5 天、每天 05:00–17:00，今天只看還沒過的小時）：
- 龍洞：同一小時 龍洞浪高 < 1.2 m、龍鳳漁港浪高 < 0.5 m、龍洞湧浪週期 < 9 秒（沒資料或 0 算過）
- 龍鳳漁港：浪高 ≤ 0.5 m、湧浪週期 < 10 秒（沒資料或 0 算過）
- 基隆嶼：浪高 < 1.8 m
連續至少 6 小時符合，那天就算可以出海。都沒有就不推播。
每個時段附上降雨機率最高值（Open-Meteo 預報，目前只顯示，不影響判斷）。

需要的 GitHub Actions secrets：
- TELEGRAM_BOT_TOKEN：機器人 token
- TELEGRAM_CHAT_IDS：要推播的聊天編號，用逗號分開

用法：
  python scripts/fishing_alert.py              檢查並推播
  python scripts/fishing_alert.py --dry-run    只印出訊息，不推播
  python scripts/fishing_alert.py --list-chats 列出按過「開始」的人（名字和聊天編號）
  python scripts/fishing_alert.py --test       不管海況，直接送一則測試訊息
  python scripts/fishing_alert.py --preview    用最新海況送一則預覽（沒有符合的日子也會送，附範例）

只用 Python 內建模組。
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

TW = timezone(timedelta(hours=8))
DATA_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "conditions.json")
DAYS = 5
START_HOUR, END_HOUR = 5, 17
MIN_HOURS = 6
MAX_DATA_AGE_HOURS = 9
WEEKDAYS = "一二三四五六日"


def hourly_map(spot):
    """回傳 {"2026-12-13T05:00": {"wave": .., "period": .., "rain": ..}}"""
    h = spot["hourly"]
    waves = h.get("wave_height_m") or []
    periods = h.get("swell_wave_period_s") or []
    rain_by_time = dict(zip(h.get("wind_time") or [], h.get("rain_prob_pct") or []))
    out = {}
    for i, t in enumerate(h["time"]):
        out[t] = {
            "wave": waves[i] if i < len(waves) else None,
            "period": periods[i] if i < len(periods) else None,
            "rain": rain_by_time.get(t),
        }
    return out


def longdong_ok(t, ld, lf):
    a, b = ld.get(t), lf.get(t)
    if not a or not b or a["wave"] is None or b["wave"] is None:
        return False
    period = a["period"]
    return a["wave"] < 1.2 and b["wave"] < 0.5 and (not period or period < 9)


def longfeng_ok(t, lf):
    a = lf.get(t)
    if not a or a["wave"] is None:
        return False
    period = a["period"]
    return a["wave"] <= 0.5 and (not period or period < 10)


def keelungyu_ok(t, ky):
    a = ky.get(t)
    return bool(a) and a["wave"] is not None and a["wave"] < 1.8


def runs(hours, ok):
    """找出連續符合的小時段，回傳長度夠的 [(開始小時, 結束小時)]。"""
    result, start, prev = [], None, None
    for h in hours:
        if ok(h):
            if start is None or h != prev + 1:
                if start is not None and prev - start + 1 >= MIN_HOURS:
                    result.append((start, prev))
                start = h
            prev = h
        else:
            if start is not None and prev - start + 1 >= MIN_HOURS:
                result.append((start, prev))
            start = None
    if start is not None and prev - start + 1 >= MIN_HOURS:
        result.append((start, prev))
    return result


def build_message(data, now, preview=False):
    updated = datetime.fromisoformat(data["updated_at"])
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=TW)
    if now - updated > timedelta(hours=MAX_DATA_AGE_HOURS):
        print(f"資料太舊（{data['updated_at']}），這次不推播")
        return None

    spots = {s["id"]: hourly_map(s) for s in data["spots"]}
    ld, lf, ky = spots["longdong"], spots["longfeng"], spots["keelungyu"]
    rules = [
        ("龍洞", lambda t: longdong_ok(t, ld, lf), ld),
        ("龍鳳漁港", lambda t: longfeng_ok(t, lf), lf),
        ("基隆嶼", lambda t: keelungyu_ok(t, ky), ky),
    ]

    lines = []
    for offset in range(DAYS):
        day = (now + timedelta(days=offset)).date()
        first = START_HOUR
        if offset == 0:
            first = max(START_HOUR, now.hour + 1)
        hours = list(range(first, END_HOUR + 1))
        if not hours:
            continue
        key = lambda h: f"{day.isoformat()}T{h:02d}:00"
        for name, ok, hourly in rules:
            for s, e in runs(hours, lambda h: ok(key(h))):
                waves = [hourly[key(h)]["wave"] for h in range(s, e + 1)]
                rains = [hourly[key(h)]["rain"] for h in range(s, e + 1)]
                rains = [r for r in rains if r is not None]
                rain_text = f"，降雨機率最高 {max(rains):.0f}%" if rains else "，降雨機率沒資料"
                label = f"{day.month}/{day.day}（{WEEKDAYS[day.weekday()]}）"
                lo, hi = f"{min(waves):.1f}", f"{max(waves):.1f}"
                wave_text = lo if lo == hi else f"{lo}–{hi}"
                lines.append(f"{name}可以出海：{label}{s:02d}:00–{e:02d}:00，浪高 {wave_text} m{rain_text}")

    if not lines:
        print("這 5 天沒有符合條件的日子，不推播")
        if preview:
            return ("【預覽】這 5 天都沒有符合條件的日子，所以晚上 7 點 50不會推播。\n"
                    "符合時內容會長這樣（範例）：\n\n你的出海提醒：\n"
                    "基隆嶼可以出海：12/16（三）06:00–14:00，浪高 1.3–1.7 m，降雨機率最高 20%")
        return None
    text = "你的出海提醒：\n" + "\n".join(lines)
    return ("【預覽】晚上 7 點 50會推播這則：\n\n" + text) if preview else text


def telegram(token, method, params=None):
    url = f"https://api.telegram.org/bot{token}/{method}"
    body = urllib.parse.urlencode(params or {}).encode()
    req = urllib.request.Request(url, data=body)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def list_chats(token):
    me = telegram(token, "getMe").get("result", {})
    print(f"這個 token 是機器人 @{me.get('username')} 的")
    hook = telegram(token, "getWebhookInfo").get("result", {})
    if hook.get("url"):
        print("這個機器人有設定 webhook，訊息會被別的地方收走，這裡讀不到。")
    result = telegram(token, "getUpdates").get("result", [])
    seen = {}
    for u in result:
        msg = u.get("message") or u.get("my_chat_member") or {}
        chat = msg.get("chat") or {}
        if chat.get("id") is not None:
            seen[chat["id"]] = chat.get("first_name") or chat.get("title") or "（沒有名字）"
    if not seen:
        print("最近 24 小時內讀不到任何訊息。請對上面這個機器人傳一句話（例如 hi），馬上再執行一次。")
        print("如果還是讀不到，可能有別的程式也在用這個 token 收訊息，把訊息先收走了。")
        return
    print("按過「開始」的人（名字：聊天編號）：")
    for cid, name in seen.items():
        print(f"  {name}：{cid}")
    print("把要收提醒的聊天編號用逗號連起來，存成 secret TELEGRAM_CHAT_IDS，例如 111,222")


def main():
    args = set(sys.argv[1:])
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()

    if "--list-chats" in args:
        if not token:
            sys.exit("還沒設定 TELEGRAM_BOT_TOKEN")
        list_chats(token)
        return

    preview = "--preview" in args
    if "--test" in args:
        text = "出海提醒測試：推播設定成功，之後每天晚上 7 點 50檢查，可以出海才會通知。"
    else:
        with open(DATA_PATH, encoding="utf-8") as f:
            data = json.load(f)
        text = build_message(data, datetime.now(TW), preview)
        if text is None:
            return
    print(text)
    if "--dry-run" in args:
        return

    chat_ids = [c.strip() for c in os.environ.get("TELEGRAM_CHAT_IDS", "").split(",") if c.strip()]
    if not token or not chat_ids:
        sys.exit("還沒設定 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_IDS，沒有推播")
    only = os.environ.get("ONLY_NAME", "").strip()
    if only:  # 只送給名字相符的人（例如預覽只給自己看）
        chat_ids = [c for c in chat_ids
                    if telegram(token, "getChat", {"chat_id": c}).get("result", {}).get("first_name") == only]
        print(f"只送給名字是 {only} 的人，共 {len(chat_ids)} 位")
        if not chat_ids:
            sys.exit("找不到這個名字")
    failed = 0
    for i, cid in enumerate(chat_ids, 1):
        try:
            telegram(token, "sendMessage", {"chat_id": cid, "text": text})
            print(f"第 {i} 位已送出")
        except Exception as e:  # 不印網址，避免露出 token
            failed += 1
            print(f"第 {i} 位送出失敗：{type(e).__name__} {getattr(e, 'code', '')}")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
