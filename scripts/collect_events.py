import json
import os
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlencode
from urllib.request import urlopen, Request

MIN_SCALE = 5000
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_PATH = os.path.join(BASE_DIR, "data", "annual_master.json")
OUTPUT_DIR = os.path.join(BASE_DIR, "docs", "api")

REGIONS = [
    "hokkaido_tohoku",
    "kanto",
    "chubu",
    "kansai",
    "chugoku_shikoku",
    "kyushu_okinawa",
]


def classify_region(lat: float, lng: float) -> str:
    if lat >= 37.5:
        return "hokkaido_tohoku"
    if lat >= 34.8 and lng >= 138.8:
        return "kanto"
    if lng >= 136.2 and lat < 37.5:
        return "chubu"
    if 134.3 <= lng < 136.2 and lat >= 33.4:
        return "kansai"
    if 131.0 <= lng < 134.3 and lat >= 32.5:
        return "chugoku_shikoku"
    return "kyushu_okinawa"


def normalize_status(raw: str) -> str:
    s = str(raw or "").strip().lower()
    if s in ("cancelled", "canceled", "中止"):
        return "cancelled"
    if s in ("postponed", "rescheduled", "延期"):
        return "postponed"
    return "scheduled"


def fetch_json(url: str, headers: dict | None = None) -> object:
    hdrs = {"User-Agent": "HotelSurgeBot/1.0"}
    if headers:
        hdrs.update(headers)
    req = Request(url, headers=hdrs)
    with urlopen(req, timeout=20) as res:
        return json.loads(res.read().decode("utf-8"))


def fetch_tokyo_opendata_events() -> list[dict]:
    """東京都オープンデータAPI (認証不要・無料)"""
    events = []
    try:
        data = fetch_json("https://api.data.metro.tokyo.lg.jp/v1/Event")
        rows = data[0] if isinstance(data, list) and data and isinstance(data[0], list) else (data if isinstance(data, list) else [])
        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            title = row.get("イベント名") or row.get("title")
            start = (row.get("開始日") or row.get("startDate") or "")[:10]
            end = (row.get("終了日") or row.get("endDate") or start)[:10]
            lat = row.get("緯度") or row.get("lat")
            lng = row.get("経度") or row.get("lng")
            if not (title and start and lat and lng):
                continue
            events.append({
                "id": f"tokyo_od_{idx}",
                "title": str(title),
                "venue": str(row.get("場所名称") or row.get("開催場所") or "東京都内会場"),
                "lat": float(lat),
                "lng": float(lng),
                "startDate": start,
                "endDate": end or start,
                "scale": int(row.get("定員") or 5000),
                "awayRate": 0.35,
                "status": normalize_status(row.get("状態")),
                "category": "都イベント",
            })
    except Exception as exc:
        print(f"Tokyo OpenData skipped: {exc}")
    return events


def fetch_kawasaki_events(today_str: str, limit_str: str) -> list[dict]:
    """川崎市オープンデータ イベントAPI (認証不要・無料)"""
    events = []
    try:
        qs = urlencode({"page": 1, "format": "JSON", "from": today_str, "to": limit_str})
        data = fetch_json(f"https://eventapp.city.kawasaki.jp/data/api/v1/events?{qs}")
        rows = data.get("events", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            title = row.get("event_name") or row.get("title")
            start = (row.get("start_date") or "")[:10]
            end = (row.get("end_date") or start)[:10]
            lat = row.get("latitude") or row.get("lat")
            lng = row.get("longitude") or row.get("lng")
            if not (title and start and lat and lng):
                continue
            events.append({
                "id": f"kawasaki_{row.get('id', idx)}",
                "title": str(title),
                "venue": str(row.get("place_name") or "川崎市内会場"),
                "lat": float(lat),
                "lng": float(lng),
                "startDate": start,
                "endDate": end or start,
                "scale": int(row.get("capacity") or 5000),
                "awayRate": 0.30,
                "status": normalize_status(row.get("condition")),
                "category": "市イベント",
            })
    except Exception as exc:
        print(f"Kawasaki OpenData skipped: {exc}")
    return events


def fetch_connpass_events() -> list[dict]:
    """connpass API v2 (無料プランキー: 12秒1リクエスト・1日100リクエスト上限対応)"""
    api_key = os.environ.get("CONNPASS_API_KEY", "").strip()
    if not api_key:
        return []
    events = []
    try:
        now = date.today()
        ym_list = [
            f"{now.year}{now.month:02d}",
            f"{(now + timedelta(days=32)).year}{(now + timedelta(days=32)).month:02d}",
        ]
        for i, ym in enumerate(ym_list):
            if i > 0:
                time.sleep(12.5)
            qs = urlencode({"ym": ym, "count": 100})
            data = fetch_json(
                f"https://connpass.com/api/v2/events/?{qs}",
                headers={"X-API-Key": api_key},
            )
            for ev in data.get("events", []):
                lat = ev.get("lat")
                lng = ev.get("lon")
                if not (lat and lng):
                    continue
                cap = int(ev.get("limit") or ev.get("accepted") or 0)
                if cap < MIN_SCALE:
                    continue
                start = (ev.get("started_at") or "")[:10]
                end = (ev.get("ended_at") or start)[:10]
                if not start:
                    continue
                events.append({
                    "id": f"connpass_{ev.get('id')}",
                    "title": str(ev.get("title", "技術カンファレンス")),
                    "venue": str(ev.get("place") or ev.get("address") or "開催会場"),
                    "lat": float(lat),
                    "lng": float(lng),
                    "startDate": start,
                    "endDate": end or start,
                    "scale": cap,
                    "awayRate": 0.50,
                    "status": "scheduled",
                    "category": "カンファレンス",
                })
    except Exception as exc:
        print(f"connpass API v2 skipped: {exc}")
    return events


def fetch_public_feeds(today_str: str, limit_str: str) -> list[dict]:
    fetched = []
    fetched.extend(fetch_tokyo_opendata_events())
    fetched.extend(fetch_kawasaki_events(today_str, limit_str))
    fetched.extend(fetch_connpass_events())

    extra_urls = [u.strip() for u in os.environ.get("PUBLIC_EVENT_FEEDS", "").split(",") if u.strip()]
    for url in extra_urls:
        try:
            items = fetch_json(url)
            if isinstance(items, list):
                fetched.extend(items)
        except Exception as exc:
            print(f"Feed skipped ({url}): {exc}")
    return fetched


def main() -> None:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(MASTER_PATH, "r", encoding="utf-8") as f:
        master_events = json.load(f)

    today_str = date.today().isoformat()
    limit_str = (date.today() + timedelta(days=400)).isoformat()
    raw_events = master_events + fetch_public_feeds(today_str, limit_str)

    buckets = {r: [] for r in REGIONS}
    merged_map = {}

    for ev in raw_events:
        scale = int(ev.get("scale", 0))
        if scale < MIN_SCALE:
            continue
        end_date = ev.get("endDate") or ev.get("startDate")
        if not ev.get("startDate") or end_date < today_str or ev["startDate"] > limit_str:
            continue

        ev["status"] = normalize_status(ev.get("status"))
        dedup_key = (ev["title"], ev["venue"], round(float(ev["lat"]), 3))
        if dedup_key in merged_map:
            # 後続フィードに延期・中止ステータスがあれば優先上書き
            if ev["status"] in ("cancelled", "postponed"):
                merged_map[dedup_key].update(ev)
            continue
        merged_map[dedup_key] = ev

    all_events = list(merged_map.values())
    for ev in all_events:
        region = ev.get("region") or classify_region(float(ev["lat"]), float(ev["lng"]))
        if region in buckets:
            buckets[region].append(ev)

    for region, items in buckets.items():
        with open(os.path.join(OUTPUT_DIR, f"{region}.json"), "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)

    with open(os.path.join(OUTPUT_DIR, "all.json"), "w", encoding="utf-8") as f:
        json.dump(all_events, f, ensure_ascii=False, indent=2)

    with open(os.path.join(BASE_DIR, "docs", "events.json"), "w", encoding="utf-8") as f:
        json.dump(all_events, f, ensure_ascii=False, indent=2)

    print(f"[{datetime.now().isoformat()}] Generated {len(all_events)} events across {len(REGIONS)} regions.")


if __name__ == "__main__":
    main()
