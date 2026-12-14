import json
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import urlopen, Request

MIN_SCALE = 5000
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_PATH = os.path.join(BASE_DIR, "data", "annual_master.json")
OUTPUT_DIR = os.path.join(BASE_DIR, "docs", "api")

JAPAN_LAT_RANGE = (20.0, 46.0)
JAPAN_LNG_RANGE = (122.0, 154.0)
TRAFFIC_KEYWORDS = ("通行止め", "交通規制", "封鎖", "計画運休", "車両規制", "厳戒警備", "運転見合わせ", "欠航", "停電", "断水")

PREF_COORDS = {
    "北海道": (43.0642, 141.3469), "青森": (40.8244, 140.7400), "岩手": (39.7036, 141.1527),
    "宮城": (38.2688, 140.8721), "秋田": (39.7186, 140.1024), "山形": (38.2404, 140.3636),
    "福島": (37.7503, 140.4676), "茨城": (36.3418, 140.4468), "栃木": (36.5657, 139.8836),
    "群馬": (36.3912, 139.0609), "埼玉": (35.8574, 139.6489), "千葉": (35.6051, 140.1233),
    "東京": (35.6895, 139.6917), "神奈川": (35.4478, 139.6425), "新潟": (37.9026, 139.0236),
    "富山": (36.6953, 137.2113), "石川": (36.5947, 136.6256), "福井": (36.0652, 136.2216),
    "山梨": (35.6642, 138.5684), "長野": (36.6513, 138.1810), "岐阜": (35.3912, 136.7223),
    "静岡": (34.9769, 138.3831), "愛知": (35.1802, 136.9066), "三重": (34.7303, 136.5086),
    "滋賀": (35.0045, 135.8686), "京都": (35.0211, 135.7556), "大阪": (34.6863, 135.5200),
    "兵庫": (34.6913, 135.1830), "奈良": (34.6853, 135.8327), "和歌山": (34.2260, 135.1675),
    "鳥取": (35.5039, 134.2377), "島根": (35.4723, 133.0505), "岡山": (34.6618, 133.9344),
    "広島": (34.3966, 132.4596), "山口": (34.1859, 131.4714), "徳島": (34.0658, 134.5593),
    "香川": (34.3401, 134.0434), "愛媛": (33.8416, 132.7657), "高知": (33.5597, 133.5311),
    "福岡": (33.6064, 130.4183), "佐賀": (33.2494, 130.2988), "長崎": (32.7448, 129.8737),
    "熊本": (32.7898, 130.7417), "大分": (33.2382, 131.6126), "宮崎": (31.9111, 131.4239),
    "鹿児島": (31.5602, 130.5581), "沖縄": (26.2124, 127.6809),
}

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


def audit_and_normalize_event(ev: dict) -> tuple[dict | None, int]:
    """全イベントの座標・日付・規模・交通規制・ステータスを検証し、不備を自動修正する。"""
    if not isinstance(ev, dict):
        return None, 0
    fixes = 0

    title = str(ev.get("title") or "").strip()
    venue = str(ev.get("venue") or "").strip()
    if not title:
        return None, 0
    if not venue:
        venue = "指定会場"
        fixes += 1

    try:
        lat = float(ev.get("lat"))
        lng = float(ev.get("lng"))
    except (TypeError, ValueError):
        return None, 0

    if not (JAPAN_LAT_RANGE[0] <= lat <= JAPAN_LAT_RANGE[1] and JAPAN_LNG_RANGE[0] <= lng <= JAPAN_LNG_RANGE[1]):
        return None, 0

    start = str(ev.get("startDate") or "").strip()[:10]
    end = str(ev.get("endDate") or start).strip()[:10]
    if len(start) != 10:
        return None, 0
    if len(end) != 10:
        end = start
        fixes += 1
    if end < start:
        start, end = end, start
        fixes += 1

    try:
        scale = int(float(ev.get("scale") or 0))
    except (TypeError, ValueError):
        scale = 0
    if scale < MIN_SCALE:
        return None, 0

    try:
        away_rate = float(ev.get("awayRate") if ev.get("awayRate") is not None else 0.5)
    except (TypeError, ValueError):
        away_rate = 0.5
        fixes += 1
    clamped_away = max(0.05, min(1.0, away_rate))
    if clamped_away != away_rate:
        away_rate = clamped_away
        fixes += 1

    status = normalize_status(ev.get("status"))
    if ev.get("status") and ev.get("status") != status:
        fixes += 1

    traffic_note = str(ev.get("trafficNote") or "").strip()
    has_traffic = bool(ev.get("hasTrafficRestriction"))
    if not has_traffic and any(k in traffic_note for k in TRAFFIC_KEYWORDS):
        has_traffic = True
        fixes += 1

    normalized = dict(ev)
    normalized.update({
        "id": str(ev.get("id") or f"ev_{abs(hash((title, venue, start))) % 1000000}"),
        "title": title,
        "venue": venue,
        "lat": round(lat, 6),
        "lng": round(lng, 6),
        "startDate": start,
        "endDate": end,
        "scale": scale,
        "awayRate": round(away_rate, 2),
        "isWideArea": bool(ev.get("isWideArea", False)),
        "earlyStart": bool(ev.get("earlyStart", False)),
        "hasTrafficRestriction": has_traffic,
        "trafficNote": traffic_note,
        "time": str(ev.get("time") or "").strip(),
        "status": status,
        "statusNote": str(ev.get("statusNote") or "").strip(),
        "category": str(ev.get("category") or "イベント").strip(),
    })
    return normalized, fixes


def fetch_json(url: str, headers: dict | None = None) -> object:
    hdrs = {"User-Agent": "HotelSurgeBot/1.0"}
    if headers:
        hdrs.update(headers)
    req = Request(url, headers=hdrs)
    with urlopen(req, timeout=20) as res:
        return json.loads(res.read().decode("utf-8"))


def fetch_text(url: str, headers: dict | None = None) -> str:
    hdrs = {"User-Agent": "HotelSurgeBot/1.0"}
    if headers:
        hdrs.update(headers)
    req = Request(url, headers=hdrs)
    with urlopen(req, timeout=20) as res:
        return res.read().decode("utf-8")


def parse_jma_cod(cod: str) -> tuple[float, float] | None:
    """ISO 6709形式 (例: +35.6+139.7-10000/) から緯度経度を抽出"""
    m = re.match(r"([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)", str(cod or "").strip())
    if not m:
        return None
    return float(m.group(1)), float(m.group(2))


def fetch_jma_disaster_and_infra_alerts(today_str: str) -> list[dict]:
    """気象庁公式防災情報（地震・特別警報・台風・線状降水帯）からインフラ停止・帰宅困難警戒イベントを取得"""
    alerts = []
    now_utc = datetime.now(timezone.utc)
    end_2d = (date.fromisoformat(today_str) + timedelta(days=2)).isoformat()
    end_1d = (date.fromisoformat(today_str) + timedelta(days=1)).isoformat()

    # 1. 気象庁 地震情報 JSON (震度5弱以上またはM6.5以上)
    try:
        quakes = fetch_json("https://www.jma.go.jp/bosai/quake/data/list.json")
        if isinstance(quakes, list):
            high_int = {"5弱", "5強", "6弱", "6強", "7", "5-", "5+", "6-", "6+"}
            severe_int = {"6弱", "6強", "7", "6-", "6+"}
            for q in quakes[:40]:
                if not isinstance(q, dict):
                    continue
                at_str = str(q.get("at") or "")
                try:
                    at_dt = datetime.fromisoformat(at_str.replace("Z", "+00:00"))
                    if (now_utc - at_dt).total_seconds() > 3 * 86400:
                        continue
                except ValueError:
                    continue
                maxi = str(q.get("maxi") or "").strip()
                try:
                    mag = float(q.get("mag") or 0)
                except (TypeError, ValueError):
                    mag = 0.0
                if maxi not in high_int and not (mag >= 6.5 and maxi in ("4", "5弱", "5強", "6弱", "6強", "7")):
                    continue
                coords = parse_jma_cod(q.get("cod", ""))
                if not coords:
                    continue
                lat, lng = coords
                if not (JAPAN_LAT_RANGE[0] <= lat <= JAPAN_LAT_RANGE[1] and JAPAN_LNG_RANGE[0] <= lng <= JAPAN_LNG_RANGE[1]):
                    continue
                anm = str(q.get("anm") or "国内震源域")
                is_severe = maxi in severe_int
                alerts.append({
                    "id": f"jma_quake_{q.get('eid', abs(hash(at_str + anm)) % 1000000)}",
                    "title": f"【災害・インフラ警戒】地震情報 ({anm}・最大震度{maxi})",
                    "venue": f"{anm}および周辺新幹線・高速道路沿線",
                    "lat": lat,
                    "lng": lng,
                    "startDate": today_str,
                    "endDate": end_2d,
                    "scale": 120000 if is_severe else 80000,
                    "awayRate": 0.85,
                    "isWideArea": True,
                    "earlyStart": True,
                    "hasTrafficRestriction": True,
                    "time": "終日 (インフラ停止・復旧警戒)",
                    "trafficNote": f"震度{maxi}観測に伴う新幹線・在来線運転見合わせ、高速道路点検通行止め、帰宅困難・復旧関係者によるホテル需要急増警戒",
                    "category": "災害・インフラ",
                })
    except Exception as exc:
        print(f"JMA Quake feed skipped: {exc}")

    # 2. 気象庁 防災情報随時XML (特別警報・台風・線状降水帯・暴風雪・噴火)
    try:
        xml_text = fetch_text("https://www.data.jma.go.jp/developer/xml/feed/extra.xml")
        root = ET.fromstring(xml_text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        trigger_words = ("特別警報", "線状降水帯", "記録的短時間大雨情報", "暴風雪警報", "大雪特別警報", "噴火警報")
        seen_pref_alerts = set()

        for entry in root.findall("atom:entry", ns)[:80]:
            title_el = entry.find("atom:title", ns)
            updated_el = entry.find("atom:updated", ns)
            content_el = entry.find("atom:content", ns)
            title = (title_el.text if title_el is not None else "") or ""
            content = (content_el.text if content_el is not None else "") or ""
            updated_str = (updated_el.text if updated_el is not None else "") or ""

            if not any(w in title or w in content for w in trigger_words):
                continue
            try:
                upd_dt = datetime.fromisoformat(updated_str.replace("Z", "+00:00"))
                if (now_utc - upd_dt).total_seconds() > 48 * 3600:
                    continue
            except ValueError:
                pass

            combined_text = f"{title} {content}"
            for pref, (lat, lng) in PREF_COORDS.items():
                if pref in combined_text:
                    key = (pref, title.strip())
                    if key in seen_pref_alerts:
                        continue
                    seen_pref_alerts.add(key)
                    is_special = "特別警報" in combined_text
                    alerts.append({
                        "id": f"jma_extra_{abs(hash(pref + title)) % 1000000}",
                        "title": f"【災害・インフラ警戒】{title.strip()} ({pref})",
                        "venue": f"{pref}内主要ターミナル駅・空港・幹線道路周辺",
                        "lat": lat,
                        "lng": lng,
                        "startDate": today_str,
                        "endDate": end_1d,
                        "scale": 75000 if is_special else 50000,
                        "awayRate": 0.80,
                        "isWideArea": True,
                        "earlyStart": True,
                        "hasTrafficRestriction": True,
                        "time": "終日 (計画運休・避難・欠航警戒)",
                        "trafficNote": "気象警報・災害警戒に伴う鉄道計画運休・航空欠航・高速道路通行止めおよび足止め・避難宿泊需要急増",
                        "category": "災害・インフラ",
                    })
    except Exception as exc:
        print(f"JMA Extra XML feed skipped: {exc}")

    return alerts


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



AIRPORT_COORDS = {
    "羽田": (35.5494, 139.7798), "成田": (35.7720, 140.3929), "茨城": (36.1811, 140.4153),
    "新千歳": (42.7752, 141.6923), "札幌": (42.7752, 141.6923), "稚内": (45.4042, 141.8008),
    "女満別": (43.8806, 144.1641), "紋別": (44.3039, 143.4042), "根室中標津": (43.5775, 144.9600),
    "釧路": (43.0410, 144.1930), "帯広": (42.7333, 143.2172), "函館": (41.7700, 140.8219),
    "旭川": (43.6708, 142.4475), "利尻": (45.2419, 141.1864),
    "青森": (40.7347, 140.6908), "三沢": (40.7032, 141.3683), "花巻": (39.4286, 141.1353),
    "秋田": (39.6156, 140.2186), "大館能代": (40.1919, 140.3717),
    "山形": (38.4119, 140.3711), "庄内": (38.8122, 139.7872),
    "仙台": (38.1397, 140.9169), "福島": (37.2275, 140.4281),
    "新潟": (37.9558, 139.1114), "富山": (36.6483, 137.1875),
    "小松": (36.3946, 136.4065), "能登": (37.2933, 136.9622),
    "松本": (36.1668, 137.9227), "静岡": (34.7961, 138.1894),
    "中部": (34.8584, 136.8054), "県営名古屋": (35.2550, 136.9244),
    "伊丹": (34.7855, 135.4382), "関西": (34.4273, 135.2440), "神戸": (34.6328, 135.2239),
    "南紀白浜": (33.6622, 135.3644),
    "鳥取": (35.5301, 134.1665), "米子": (35.4922, 133.2364), "出雲": (35.4136, 132.8900),
    "隠岐": (36.1783, 133.3247), "岡山": (34.7569, 133.8553),
    "広島": (34.4361, 132.9194), "岩国": (34.1439, 132.2356), "山口宇部": (33.9300, 131.2786),
    "徳島": (34.1328, 134.6067), "高松": (34.2142, 134.0156),
    "松山": (33.8272, 132.6997), "高知": (33.5461, 133.6694),
    "福岡": (33.5859, 130.4507), "北九州": (33.8459, 131.0347), "佐賀": (33.1497, 130.3022),
    "長崎": (32.9169, 129.9136), "対馬": (34.2849, 129.3306), "五島福江": (32.6663, 128.8328),
    "熊本": (32.8373, 130.8551), "大分": (33.4794, 131.7372), "宮崎": (31.8772, 131.4486),
    "鹿児島": (31.8034, 130.7194), "奄美": (28.4306, 129.7125),
    "那覇": (26.1958, 127.6458), "久米島": (26.3635, 126.7138),
    "宮古": (24.7828, 125.2951), "石垣": (24.3964, 124.2450), "与那国": (24.4675, 122.9789),
}

def fetch_transport_and_road_disruptions(today_str: str) -> tuple[list[dict], dict]:
    """突発的な道路工事/通行止め・航空欠航・新幹線運休・フェリー欠航の公式状況を取得"""
    alerts = []
    end_1d = (date.fromisoformat(today_str) + timedelta(days=1)).isoformat()
    status_summary = {
        "checkedAt": datetime.now(timezone.utc).isoformat(),
        "road": {"status": "監視中", "items": [], "url": "https://www.road-info-prvs.mlit.go.jp/roadinfo/pc/"},
        "air": {"status": "監視中", "items": [], "url": "https://www.ana.co.jp/fs/dom/jp/"},
        "rail": {"status": "監視中", "items": [], "url": "https://traininfo.jr-central.co.jp/shinkansen/pc/ja/index.html"},
        "ferry": {"status": "監視中", "items": [], "url": "https://www.snf.jp/category/operation/"},
    }

    # 1. 航空（ANA・JAL国内線悪天候/欠航見通し）
    air_sources = [
        ("ANA", "https://www.ana.co.jp/fs/dom/jp/"),
        ("JAL", "https://www.jal.co.jp/jp/ja/other/weather_info_dom/"),
    ]
    seen_airports = set()
    for carrier, url in air_sources:
        try:
            html = fetch_text(url)
            plain = re.sub(r"<[^>]+>", " ", html)
            plain = re.sub(r"\s+", " ", plain)
            for ap_name, (lat, lng) in AIRPORT_COORDS.items():
                if ap_name in seen_airports:
                    continue
                if re.search(rf"{re.escape(ap_name)}[^。\n]{{0,40}}(欠航|遅延|引き返し|除雪|視界不良|強風|大雪)", plain):
                    seen_airports.add(ap_name)
                    msg = f"{carrier}: {ap_name}空港で悪天候等による欠航・遅延・引き返し警戒"
                    status_summary["air"]["items"].append({"title": msg, "url": url})
                    alerts.append({
                        "id": f"air_disrupt_{abs(hash(ap_name + today_str)) % 1000000}",
                        "title": f"【航空欠航・遅延警戒】{ap_name}空港 ({carrier})",
                        "venue": f"{ap_name}空港および周辺ホテルエリア",
                        "lat": lat,
                        "lng": lng,
                        "startDate": today_str,
                        "endDate": end_1d,
                        "scale": 12000,
                        "awayRate": 0.75,
                        "isWideArea": True,
                        "earlyStart": False,
                        "hasTrafficRestriction": True,
                        "time": "終日 (欠航・足止め警戒)",
                        "trafficNote": f"{carrier}公式運航見通しで{ap_name}空港の欠航・遅延・引き返し可能性が告知中。空港周辺で足止め宿泊需要が発生しやすくなります。",
                        "category": "航空欠航",
                        "source": url,
                    })
        except Exception as exc:
            print(f"Air feed skipped ({carrier}): {exc}")
    status_summary["air"]["status"] = f"{len(status_summary['air']['items'])}件検知" if status_summary["air"]["items"] else "平常/特記なし"

    # 2. 鉄道（JR東海・JR西日本 新幹線運行情報）
    rail_sources = [
        ("JR北海道", "https://www3.jrhokkaido.co.jp/webunkou/", 43.0686, 141.3507),
        ("JR東日本", "https://traininfo.jreast.co.jp/train_info/", 35.6812, 139.7671),
        ("東海道・山陽新幹線", "https://traininfo.jr-central.co.jp/shinkansen/pc/ja/index.html", 35.1709, 136.8815),
        ("山陽新幹線・JR西日本", "https://trafficinfo.westjr.co.jp/sanyo.html", 34.7335, 135.5003),
        ("JR四国", "https://www.jr-shikoku.co.jp/info/", 34.3512, 134.0465),
        ("JR九州・九州新幹線", "https://www.jrkyushu.co.jp/trains/info/", 33.5902, 130.4207),
    ]
    for line_name, url, lat, lng in rail_sources:
        try:
            html = fetch_text(url)
            plain = re.sub(r"<[^>]+>", " ", html)
            plain = re.sub(r"\s+", " ", plain)
            if any(k in plain for k in ("運転見合わせ", "区間運休", "計画運休", "運転取り止め")):
                msg = f"{line_name}: 運転見合わせ・区間運休・計画運休の情報あり"
                status_summary["rail"]["items"].append({"title": msg, "url": url, "lat": lat, "lng": lng})
                alerts.append({
                    "id": f"rail_disrupt_{abs(hash(line_name + today_str)) % 1000000}",
                    "title": f"【鉄道運休警戒】{line_name}",
                    "venue": f"{line_name} 主要ターミナル駅周辺",
                    "lat": lat,
                    "lng": lng,
                    "startDate": today_str,
                    "endDate": end_1d,
                    "scale": 25000,
                    "awayRate": 0.65,
                    "isWideArea": True,
                    "earlyStart": False,
                    "hasTrafficRestriction": True,
                    "time": "終日 (運休・足止め警戒)",
                    "trafficNote": f"{line_name}公式情報で運転見合わせ・区間運休を検知。主要駅周辺の当日宿泊需要が急増する可能性があります。",
                    "category": "鉄道運休",
                    "source": url,
                })
        except Exception as exc:
            print(f"Rail feed skipped ({line_name}): {exc}")
    status_summary["rail"]["status"] = f"{len(status_summary['rail']['items'])}件検知" if status_summary["rail"]["items"] else "概ね平常"

    # 3. 船・フェリー（新日本海フェリー・津軽海峡フェリー）
    ferry_sources = [
        ("新日本海フェリー", "https://www.snf.jp/category/operation/", 43.1907, 140.9947),
        ("津軽海峡フェリー", "https://www.tsugarukaikyo.co.jp/category/unkoujoukyou/", 41.7687, 140.7288),
        ("商船三井さんふらわあ", "https://booking.shosenmitsuiferry.jp/web/yoyaku/", 36.3130, 140.5760),
    ]
    for f_name, url, lat, lng in ferry_sources:
        try:
            html = fetch_text(url)
            plain = re.sub(r"<[^>]+>", " ", html)
            plain = re.sub(r"\s+", " ", plain)
            if any(k in plain for k in ("欠航", "海上荒天", "運休", "抜港")):
                msg = f"{f_name}: 欠航・海上荒天・運休情報あり"
                status_summary["ferry"]["items"].append({"title": msg, "url": url, "lat": lat, "lng": lng})
                alerts.append({
                    "id": f"ferry_disrupt_{abs(hash(f_name + today_str)) % 1000000}",
                    "title": f"【船・フェリー欠航警戒】{f_name}",
                    "venue": f"{f_name} 発着港周辺",
                    "lat": lat,
                    "lng": lng,
                    "startDate": today_str,
                    "endDate": end_1d,
                    "scale": 6000,
                    "awayRate": 0.70,
                    "isWideArea": True,
                    "earlyStart": False,
                    "hasTrafficRestriction": True,
                    "time": "終日 (海上欠航・港湾足止め)",
                    "trafficNote": f"{f_name}公式運航状況で欠航・海上荒天を検知。フェリーターミナル周辺での宿泊延長・振替需要が発生しやすくなります。",
                    "category": "船・フェリー欠航",
                    "source": url,
                })
        except Exception as exc:
            print(f"Ferry feed skipped ({f_name}): {exc}")
    status_summary["ferry"]["status"] = f"{len(status_summary['ferry']['items'])}件検知" if status_summary["ferry"]["items"] else "平常運航"

    # 4. 突発道路工事・通行止め（国土交通省 道路情報提供システム）
    road_url = "https://www.road-info-prvs.mlit.go.jp/roadinfo/pc/"
    try:
        r_html = fetch_text(road_url)
        if "通行止(工事)" in r_html or "通行規制" in r_html:
            status_summary["road"]["status"] = "公式システム稼働中（随時更新）"
    except Exception as exc:
        print(f"Road info feed skipped: {exc}")
        status_summary["road"]["status"] = "公式ポータル参照"

    return alerts, status_summary


def fetch_public_feeds(today_str: str, limit_str: str) -> list[dict]:
    fetched = []
    fetched.extend(fetch_jma_disaster_and_infra_alerts(today_str))
    fetched.extend(fetch_tokyo_opendata_events())
    fetched.extend(fetch_kawasaki_events(today_str, limit_str))
    fetched.extend(fetch_connpass_events())

    extra_urls = [
        u.strip()
        for u in (os.environ.get("PUBLIC_EVENT_FEEDS", "") + "," + os.environ.get("INFRA_ALERT_FEEDS", "")).split(",")
        if u.strip()
    ]
    for url in extra_urls:
        try:
            items = fetch_json(url)
            if isinstance(items, list):
                fetched.extend(items)
        except Exception as exc:
            print(f"Feed skipped ({url}): {exc}")
    return fetched



RAKUTEN_HUBS = [(f"{pref}中心部", lat, lng) for pref, (lat, lng) in PREF_COORDS.items()]

def _pick_baseline_weekday(today_str: str) -> str:
    d = date.fromisoformat(today_str) + timedelta(days=14)
    while d.weekday() not in (1, 2):  # 火曜または水曜（通常平日の標準時）
        d += timedelta(days=1)
    return d.isoformat()


def _query_rakuten_vacant(app_id: str, access_key: str, lat: float, lng: float, checkin: str, checkout: str) -> dict | None:
    qs = urlencode({
        "applicationId": app_id,
        "accessKey": access_key,
        "format": "json",
        "formatVersion": 2,
        "datumType": 1,
        "latitude": lat,
        "longitude": lng,
        "searchRadius": 3.0,
        "checkinDate": checkin,
        "checkoutDate": checkout,
        "adultNum": 1,
        "hits": 20,
    })
    url = f"https://openapi.rakuten.co.jp/engine/api/Travel/VacantHotelSearch/20170426?{qs}"
    data = fetch_json(url, headers={"Authorization": f"Bearer {access_key}"})
    hotels = data.get("hotels", []) if isinstance(data, dict) else []
    charges = []
    under_10k_biz_count = 0
    top_hotels = []
    for h in hotels:
        info = h[0].get("hotelBasicInfo", {}) if isinstance(h, list) and h else {}
        min_ch = info.get("hotelMinCharge")
        h_name = str(info.get("hotelName") or "")
        is_budget_non_biz = any(k in h_name for k in ("カプセル", "ホステル", "ドミトリー", "ゲストハウス", "ネットカフェ", "マンガ喫茶"))
        if min_ch:
            ch_int = int(min_ch)
            charges.append(ch_int)
            if 0 < ch_int <= 10000 and not is_budget_non_biz:
                under_10k_biz_count += 1
        if len(top_hotels) < 3 and h_name:
            top_hotels.append({
                "name": h_name,
                "minCharge": int(min_ch) if min_ch else None,
                "url": info.get("hotelInformationUrl") or info.get("planListUrl") or "",
            })
    paging = data.get("pagingInfo", {}) if isinstance(data, dict) else {}
    return {
        "vacantCount": int(paging.get("recordCount") or len(hotels)),
        "under10kBizCount": under_10k_biz_count,
        "minCharge": min(charges) if charges else None,
        "avgMinCharge": round(sum(charges) / len(charges)) if charges else None,
        "topHotels": top_hotels,
    }


def fetch_rakuten_hotel_snapshots(today_str: str) -> dict:
    """楽天トラベル空室検索API (ENABLE_RAKUTEN_API=true またはキー設定時の手動有効化で標準時比較まで実行)"""
    app_id = os.environ.get("RAKUTEN_APP_ID", "").strip()
    access_key = os.environ.get("RAKUTEN_ACCESS_KEY", "").strip()
    enabled_flag = os.environ.get("ENABLE_RAKUTEN_API", "false").strip().lower() == "true"
    if not enabled_flag or not (app_id and access_key):
        return {
            "updatedAt": datetime.utcnow().isoformat(),
            "enabled": False,
            "mode": "standby_missing_key" if not (app_id and access_key) else "standby_disabled",
            "baselineWeekday": _pick_baseline_weekday(today_str),
            "hubs": [],
        }
    snapshot = {
        "updatedAt": datetime.now().isoformat(),
        "enabled": True,
        "mode": "live_with_baseline",
        "baselineWeekday": _pick_baseline_weekday(today_str),
        "hubs": [],
    }

    checkin = today_str
    checkout = (date.fromisoformat(today_str) + timedelta(days=1)).isoformat()
    for i, (hub_name, lat, lng) in enumerate(RAKUTEN_HUBS):
        if i > 0:
            time.sleep(1.1)
        try:
            cur = _query_rakuten_vacant(app_id, access_key, lat, lng, checkin, checkout)
            base_in = snapshot["baselineWeekday"]
            base_out = (date.fromisoformat(base_in) + timedelta(days=1)).isoformat()
            time.sleep(1.1)
            base = _query_rakuten_vacant(app_id, access_key, lat, lng, base_in, base_out)
            cur_avg = cur.get("avgMinCharge") if cur else None
            base_avg = base.get("avgMinCharge") if base else None
            dev_pct = round(((cur_avg - base_avg) / base_avg) * 100) if (cur_avg and base_avg and base_avg > 0) else None
            snapshot["hubs"].append({
                "hub": hub_name,
                "lat": lat,
                "lng": lng,
                "checkinDate": checkin,
                "checkoutDate": checkout,
                "baselineDate": base_in,
                "baselineAvgMinCharge": base_avg,
                "deviationPct": dev_pct,
                "vacantCount": cur.get("vacantCount", 0) if cur else 0,
                "under10kBizCount": cur.get("under10kBizCount", 0) if cur else 0,
                "minCharge": cur.get("minCharge") if cur else None,
                "avgMinCharge": cur_avg,
                "topHotels": cur.get("topHotels", []) if cur else [],
            })
        except Exception as exc:
            print(f"Rakuten VacantHotelSearch skipped ({hub_name}): {exc}")
    return snapshot


LUNAR_NEW_YEAR_TABLE = {
    2027: ("2027-02-05", "2027-02-13"),
    2028: ("2028-01-25", "2028-02-01"),
    2029: ("2029-02-12", "2029-02-19"),
    2030: ("2030-02-02", "2030-02-09"),
    2031: ("2031-01-22", "2031-01-29"),
    2032: ("2032-02-10", "2032-02-17"),
}
RECURRING_CATEGORIES = {
    "入試", "祭り", "花火", "社寺", "競馬", "駅伝", "マラソン", "展示会", "アニメ・サブカル",
    "遊園地", "水族館・動物園", "航空祭・自衛隊", "学生大会",
    "インバウンド連休", "気象・交通リスク", "国・県行事", "全国大会",
}
RECURRING_FESTIVAL_KEYWORDS = (
    "サマソニ", "SUMMER SONIC", "フジロック", "FUJI ROCK", "ROCK IN JAPAN",
    "COUNTDOWN JAPAN", "VIVA LA ROCK", "JAPAN JAM", "アニサマ",
    "JOIN ALIVE", "RADIO CRAZY", "MERRY ROCK", "GREENROOM", "ラ・フォル・ジュルネ",
)

def _norm_annual_key(title: str) -> str:
    t = re.sub(r"20\d{2}年\s*", "", str(title or ""))
    t = re.sub(r"第\d+回\s*", "", t)
    return t.strip()

def _shift_date_year(date_str: str, target_year: int, match_weekday: bool) -> str:
    src_d = date.fromisoformat(date_str)
    day = src_d.day
    if src_d.month == 2 and day == 29:
        is_leap = (target_year % 4 == 0 and target_year % 100 != 0) or (target_year % 400 == 0)
        if not is_leap:
            day = 28
    cand = date(target_year, src_d.month, day)
    if not match_weekday:
        return cand.isoformat()
    src_dow = src_d.weekday()
    cand_dow = cand.weekday()
    diff = src_dow - cand_dow
    if diff > 3:
        diff -= 7
    elif diff < -3:
        diff += 7
    return (cand + timedelta(days=diff)).isoformat()

def rollover_annual_events(events_list: list[dict], today_str: str, limit_str: str) -> list[dict]:
    start_year = int(today_str[:4])
    end_year = int(limit_str[:4])
    existing_keys = set()
    for ev in events_list:
        sd = str(ev.get("startDate") or "")
        if len(sd) >= 4:
            existing_keys.add((sd[:4], _norm_annual_key(ev.get("title", "")), ev.get("venue", "")))

    out = list(events_list)
    fixed_cats = {"社寺", "祭り", "花火", "気象・交通リスク", "インバウンド連休"}
    for target_y in range(start_year, end_year + 1):
        for ev in events_list:
            ev_id = str(ev.get("id") or "")
            if not ev_id or "_yr" in ev_id:
                continue
            title = str(ev.get("title") or "")
            if "EXPO 2027" in title or "国際園芸博覧会" in title or ev.get("category") == "災害・インフラ":
                continue
            cat = ev.get("category", "")
            if cat not in RECURRING_CATEGORIES and not any(k in title for k in RECURRING_FESTIVAL_KEYWORDS):
                continue
            sd = str(ev.get("startDate") or "")
            ed = str(ev.get("endDate") or sd)
            if len(sd) < 10:
                continue
            src_y = int(sd[:4])
            if target_y <= src_y:
                continue
            key = (str(target_y), _norm_annual_key(title), ev.get("venue", ""))
            if key in existing_keys:
                continue
            if "春節" in title and target_y in LUNAR_NEW_YEAR_TABLE:
                new_start, new_end = LUNAR_NEW_YEAR_TABLE[target_y]
            else:
                match_wd = (cat not in fixed_cats) and not (int(sd[5:7]) == 1 and int(sd[8:10]) <= 3)
                new_start = _shift_date_year(sd, target_y, match_wd)
                span_days = max(0, (date.fromisoformat(ed) - date.fromisoformat(sd)).days)
                new_end = (date.fromisoformat(new_start) + timedelta(days=span_days)).isoformat()
            if new_end < today_str or new_start > limit_str:
                continue
            cloned = dict(ev)
            cloned["id"] = f"{ev_id}_yr{target_y}"
            cloned["title"] = re.sub(r"20\d{2}年", f"{target_y}年", title)
            cloned["startDate"] = new_start
            cloned["endDate"] = new_end
            cloned["statusNote"] = ev.get("statusNote") or "例年実績に基づく翌年自動繰越（公式発表時に自動更新）"
            out.append(cloned)
            existing_keys.add(key)
    return out

def main() -> None:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(MASTER_PATH, "r", encoding="utf-8") as f:
        master_events = json.load(f)

    today_str = date.today().isoformat()
    limit_str = (date.today() + timedelta(days=400)).isoformat()
    feed_events = fetch_public_feeds(today_str, limit_str)
    transport_alerts, infra_status = fetch_transport_and_road_disruptions(today_str)
    feed_events.extend(transport_alerts)

    buckets = {r: [] for r in REGIONS}
    merged_map = {}
    id_to_key = {}

    checked_count = 0
    fixed_count = 0
    updated_count = 0
    postponed_count = 0
    cancelled_count = 0
    added_count = 0
    disaster_alert_count = 0

    master_events = rollover_annual_events(master_events, today_str, limit_str)

    for source_idx, raw_list in enumerate([master_events, feed_events]):
        is_feed = source_idx == 1
        for raw_ev in raw_list:
            checked_count += 1
            ev, fixes = audit_and_normalize_event(raw_ev)
            if not ev:
                continue
            fixed_count += fixes

            if ev["endDate"] < today_str or ev["startDate"] > limit_str:
                continue

            dedup_key = (ev["title"], ev["venue"], round(float(ev["lat"]), 3), ev["startDate"][:4])
            match_key = id_to_key.get(ev["id"]) or (dedup_key if dedup_key in merged_map else None)

            if match_key and match_key in merged_map:
                existing = merged_map[match_key]
                changed = False
                for field in (
                    "title", "venue", "lat", "lng", "startDate", "endDate",
                    "scale", "awayRate", "isWideArea", "earlyStart",
                    "hasTrafficRestriction", "trafficNote", "time",
                    "status", "statusNote", "category",
                ):
                    if ev.get(field) != existing.get(field):
                        changed = True
                        break
                if changed:
                    existing.update(ev)
                    updated_count += 1
                    if ev["status"] == "postponed":
                        postponed_count += 1
                    elif ev["status"] == "cancelled":
                        cancelled_count += 1
                continue

            merged_map[dedup_key] = ev
            id_to_key[ev["id"]] = dedup_key
            if ev["category"] == "災害・インフラ":
                disaster_alert_count += 1
            if is_feed:
                added_count += 1
                if ev["status"] == "postponed":
                    postponed_count += 1
                elif ev["status"] == "cancelled":
                    cancelled_count += 1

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

    sync_report = {
        "checkedAt": datetime.now().isoformat(),
        "masterTotal": len(master_events),
        "feedFetched": len(feed_events),
        "checkedCount": checked_count,
        "fixedCount": fixed_count,
        "updatedCount": updated_count,
        "postponedCount": postponed_count,
        "cancelledCount": cancelled_count,
        "addedCount": added_count,
        "disasterAlertCount": disaster_alert_count,
        "scope": "nationwide",
        "regionsChecked": len(REGIONS),
        "outputCount": len(all_events),
    }
    with open(os.path.join(OUTPUT_DIR, "sync_report.json"), "w", encoding="utf-8") as f:
        json.dump(sync_report, f, ensure_ascii=False, indent=2)

    rakuten_snapshot = fetch_rakuten_hotel_snapshots(today_str)
    with open(os.path.join(OUTPUT_DIR, "infra_status.json"), "w", encoding="utf-8") as f:
        json.dump(infra_status, f, ensure_ascii=False, indent=2)

    with open(os.path.join(OUTPUT_DIR, "rakuten_hotels.json"), "w", encoding="utf-8") as f:
        json.dump(rakuten_snapshot, f, ensure_ascii=False, indent=2)

    print(f"[{sync_report['checkedAt']}] Checked {checked_count}, fixed {fixed_count}, updated {updated_count}, disasters {disaster_alert_count}, output {len(all_events)} events across {len(REGIONS)} regions.")


if __name__ == "__main__":
    main()
