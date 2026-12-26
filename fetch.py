"""정부 공공데이터(data.go.kr)에서 최근 새 가게를 받아 data.json 으로 저장한다.
인증키는 코드에 적지 않는다. GitHub Secrets 의 DATA_KEY 에서 읽는다."""
import datetime as dt, json, os, re, sys, time
import urllib.error, urllib.parse, urllib.request

BASE = os.environ.get("API_BASE", "https://apis.data.go.kr/1741000")
DAYS = 40

# 업종을 늘릴 때: data.go.kr 에서 활용신청을 하고 여기에 한 줄 더한다.
SERVICES = {
    "일반음식점": "general_restaurants_v2",
    "휴게음식점": "rest_cafes_v2",
}
# 개방자치단체코드. 주소로 다시 확인하므로 다른 지역 가게는 섞이지 않는다.
AREAS = {
    "대구 중구": "3410000", "대구 동구": "3420000", "대구 서구": "3430000", "대구 남구": "3440000",
    "대구 북구": "3450000", "대구 수성구": "3460000", "대구 달서구": "3470000", "대구 달성군": "3480000",
    "대구 군위군": "5140000", "경북 경산시": "5130000",
}


class ApiError(Exception):
    pass


def call(service, code, start, page, key):
    q = urllib.parse.urlencode({
        "serviceKey": key, "pageNo": page, "numOfRows": 100, "returnType": "json",
        "cond[LCPMT_YMD::GTE]": start, "cond[OPN_ATMY_GRP_CD::EQ]": code})
    req = urllib.request.Request(f"{BASE}/{service}/info_v2?{q}", headers={"User-Agent": "Mozilla/5.0"})
    why = ""
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                text = r.read().decode("utf-8", "replace")
            break
        except urllib.error.HTTPError as e:
            why = f"HTTP {e.code} " + re.sub(r"<[^>]+>|\s+", " ", e.read().decode("utf-8", "replace"))[:200]
            if e.code in (400, 401, 403):
                raise ApiError(why)
        except OSError as e:
            why = f"연결 실패 ({type(e).__name__}: {e})"
        time.sleep(5 * (i + 1))
    else:
        raise ApiError(why)
    try:
        res = json.loads(text)["response"]
        head, body = res["header"], res.get("body") or {}
    except (ValueError, KeyError, TypeError):
        raise ApiError("알 수 없는 답: " + re.sub(r"<[^>]+>|\s+", " ", text)[:200])
    rc = str(head.get("resultCode")).strip()
    if rc in ("3", "03"):  # 해당하는 가게 없음
        return [], 0
    if rc not in ("0", "00", "000", "200"):
        raise ApiError(f"{head.get('resultCode')} {head.get('resultMsg')}")
    items = (body.get("items") or {})
    items = items.get("item", []) if isinstance(items, dict) else items
    return ([items] if isinstance(items, dict) else items or []), int(body.get("totalCount") or 0)


def digits(v):
    return re.sub(r"\D", "", str(v or ""))


def collect(service, start, today, key):
    rows, seen = [], set()
    for area, code in AREAS.items():
        page, got, kept = 1, 0, 0
        while True:
            items, total = call(service, code, start, page, key)
            got += len(items)
            for x in items:
                g = lambda k: str(x.get(k) or "").strip()
                d, name = digits(g("LCPMT_YMD"))[:8], g("BPLC_NM")
                addr, lot = g("ROAD_NM_ADDR"), g("LOTNO_ADDR")
                where = (addr or lot).split()
                sido, gu = area.split()
                full = {"대구": ("대구",), "경북": ("경상북도", "경북")}[sido]
                if not (start <= d <= today and name and len(where) > 1):
                    continue
                if not re.search("영업|정상", g("SALS_STTS_NM")) or re.search("폐업|휴업|취소|말소|중지", g("SALS_STTS_NM")):
                    continue
                if not (where[0].startswith(full) and where[1] == gu) or (name, addr or lot) in seen:
                    continue
                seen.add((name, addr or lot))
                tel = digits(g("TELNO"))
                rows.append({"d": d, "n": name, "a": addr or lot, "j": lot, "t": g("BZSTAT_SE_NM"),
                             # 휴대전화는 개인 번호일 수 있어 공개 페이지에 싣지 않는다
                             "p": g("TELNO") if 8 <= len(tel) <= 12 and not tel.startswith("01") else ""})
                kept += 1
            if not items or got >= total or page >= 50:
                break
            page += 1
            time.sleep(0.2)
        print(f"  {area}: 받음 {got}, 실음 {kept}" + ("  <- 지역 코드 확인 필요" if got and not kept else ""))
        time.sleep(0.2)
    return rows


def main():
    key = os.environ.get("DATA_KEY", "").strip()
    if not key:
        sys.exit("DATA_KEY 가 비어 있어요. Settings > Secrets and variables > Actions 에 인증키를 넣어주세요.")
    if "%" in key:
        key = urllib.parse.unquote(key)  # Encoding 키를 넣어도 되게
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
    today, start = now.strftime("%Y%m%d"), (now - dt.timedelta(days=DAYS)).strftime("%Y%m%d")
    try:
        with open("data.json", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    out, ok = {}, 0
    for sec, service in SERVICES.items():
        print(sec)
        try:
            out[sec] = {"checked": today, "rows": collect(service, start, today, key)}
            ok += 1
        except ApiError as e:
            print(f"::warning::{sec} 를 못 받았어요: {str(e).replace(key, '***')}")
            if sec in data.get("sources", {}):
                out[sec] = data["sources"][sec]  # 지난번 자료를 그대로 둔다
    if not ok:
        sys.exit("모두 실패했어요. 위의 warning 문구를 확인해 주세요.")
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump({"updated": now.strftime("%Y%m%d%H%M"), "sources": out}, f, ensure_ascii=False, indent=0)
    print("끝:", {k: len(v["rows"]) for k, v in out.items()})


if __name__ == "__main__":
    main()
