"""관세청 수출입 속보(1~10일, 1~20일, 월간)를 정책브리핑 보도자료 원문(hwpx)에서 읽는다.

사이트가 막히거나 형식이 바뀌면 이미 저장한 속보와 flash_manual.csv만 쓰고 계속 진행한다.
"""
import csv
import datetime as dt
import html
import io
import json
import re
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
CACHE, MANUAL = ROOT / "data/flash.json", ROOT / "flash_manual.csv"
SITE = "https://www.korea.kr"
UA = {"User-Agent": "Mozilla/5.0 (GDP nowcast; personal research)"}


def _get(path):
    with urllib.request.urlopen(urllib.request.Request(SITE + path, headers=UA), timeout=30) as r:
        return r.read(20_000_000)


def _plain(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def parse_title(t):
    """제목 → (연월, 일수). 월간 잠정치는 31로 둔다. 해당 없으면 None"""
    t = t.replace(" ", "")
    m = re.search(r"(?:20|['’‘])(\d\d)년(\d{1,2})월1일[~∼-](?:\d{1,2}월)?(\d{1,2})일수출입현황", t)
    if m:
        return f"20{m[1]}-{int(m[2]):02d}", int(m[3])
    m = re.match(r"20(\d\d)년(\d{1,2})월수출입현황", t)
    return (f"20{m[1]}-{int(m[2]):02d}", 31) if m else None


def hwpx_text(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = sorted(n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n))
        xml = "".join(z.read(n).decode("utf-8") for n in names)
    t = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</hp:p>", "\n", xml)))
    return "\n".join(x.strip() for x in t.splitlines() if x.strip())


def _num(s):
    return float(s.replace(",", "").replace("△", "-").replace("▲", "-"))


def parse_text(t):
    sign = lambda w: -1 if w == "감소" else 1
    a = re.search(r"수출은\s*([\d,]+)억\s*달러로\s*전년\s*동[기월]\s*대비\s*([△\d.]+)%\s*(증가|감소)", t)
    d = re.search(r"일평균\s*수출액.{0,80}?([\d.]+)%\s*(증가|감소)", t, re.S)
    if not a or not d:
        raise ValueError("증가율 문장을 찾지 못함")
    out = dict(amount=_num(a[1]), yoy=abs(_num(a[2])) * sign(a[3]), daily=float(d[1]) * sign(d[2]), items=[])
    k = re.search(r"주요품목\n금액\n증감률\n주요품목\n금액\n증감률\n(.*?)(?:\n□|\Z)", t, re.S)
    if k:
        c = k[1].split("\n")
        for i in range(0, len(c) - 2, 6):
            try:
                out["items"].append([c[i], _num(c[i + 1]), _num(c[i + 2])])
            except ValueError:
                break
    return out


def _search(a, b):
    q = urllib.parse.urlencode({"srchWord": "수출입 현황", "startDate": a, "endDate": b})
    page = _get("/briefing/pressReleaseList.do?" + q).decode("utf-8", "replace")
    for m in re.finditer(r'newsId=(\d+)[^>]*>(.*?)</a>', page, re.S):
        s = re.search(r"<strong>(.*?)</strong>", m[2], re.S)
        key = parse_title(_plain(s[1])) if s and "관세청" in m[2] else None
        if key:
            yield m[1], key


def collect(today):
    """[{month, days, amount, yoy, daily, items}] 과 경고문을 돌려준다."""
    have = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    warn = None
    try:
        for w in range(5):
            b = today - dt.timedelta(days=9 * w)
            for nid, (mon, days) in _search(b - dt.timedelta(days=8), b):
                if f"{mon}/{days}" in have:
                    continue
                page = _get(f"/briefing/pressReleaseView.do?newsId={nid}").decode("utf-8", "replace")
                ids = dict.fromkeys(re.findall(r'/common/download\.do\?fileId=(\d+)&(?:amp;)?tblKey=GMN', page))
                for fid in ids:
                    blob = _get(f"/common/download.do?fileId={fid}&tblKey=GMN")
                    if blob[:2] == b"PK":
                        have[f"{mon}/{days}"] = dict(month=mon, days=days, **parse_text(hwpx_text(blob)))
                        break
    except Exception as e:
        warn = f"관세청 속보 자동 수집 실패({type(e).__name__}: {str(e)[:80]})"
    if have:
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(have, ensure_ascii=False, indent=1), encoding="utf-8")
    out = dict(have)
    if MANUAL.exists():
        for r in csv.DictReader(MANUAL.open(encoding="utf-8-sig")):
            if r.get("month") and r.get("daily"):
                k = f'{r["month"].strip()}/{int(r["days"])}'
                out.setdefault(k, dict(month=r["month"].strip(), days=int(r["days"]), daily=float(r["daily"]),
                                       yoy=None, amount=None, items=[]))
    return sorted(out.values(), key=lambda f: (f["month"], f["days"])), warn
