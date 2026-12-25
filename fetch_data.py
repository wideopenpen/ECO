"""한국은행 ECOS에서 통계를 받는다. 인증키는 환경변수 ECOS_API_KEY로만 읽는다."""
import datetime as dt
import json
import os
import time
import urllib.parse
import urllib.request

import pandas as pd

import flash
from config import FX_DAILY, OPTIONAL, SERIES, START

BASE = "https://ecos.bok.or.kr/api/StatisticSearch"
KST = dt.timezone(dt.timedelta(hours=9))


class EcosError(RuntimeError):
    pass


def today_kst():
    return dt.datetime.now(KST).date()


def _call(key, table, cycle, start, end, item):
    path = "/".join([key, "json", "kr", "1", "10000", table, cycle, start, end,
                     urllib.parse.quote(item, safe="/*")])
    for attempt in range(4):
        try:
            with urllib.request.urlopen(f"{BASE}/{path}", timeout=40) as r:
                body = json.load(r)
            break
        except Exception as e:  # 주소에 인증키가 들어 있으므로 원문 오류는 출력하지 않는다
            if attempt == 3:
                raise EcosError(f"{table}/{item} 접속 실패 ({type(e).__name__})") from None
            time.sleep(3 * (attempt + 1))
    if "StatisticSearch" not in body:
        res = body.get("RESULT", {})
        raise EcosError(f"{table}/{item}: {res.get('CODE')} {res.get('MESSAGE')}")
    return body["StatisticSearch"]["row"]


def _to_series(rows, cycle):
    d = {}
    for r in rows:
        if r["DATA_VALUE"] in (None, ""):
            continue
        t = r["TIME"]
        if cycle == "D":
            k = pd.Timestamp(t)
        elif cycle == "A":
            k = int(t)
        elif cycle == "Q":
            k = pd.Period(t, "Q")
        else:
            k = pd.Period(f"{t[:4]}-{t[4:6]}", "M")
        if k in d:
            raise EcosError(f"{r['STAT_CODE']}: 같은 시점 값이 둘 이상입니다. 항목 코드를 확인하세요.")
        d[k] = float(r["DATA_VALUE"])
    return pd.Series(d).sort_index()


def fetch_all():
    key = os.environ.get("ECOS_API_KEY", "").strip()
    if not key:
        raise SystemExit("ECOS_API_KEY가 없습니다. 저장소 Settings → Secrets에 등록하세요.")
    t = today_kst()
    ends = {"A": str(t.year), "M": f"{t:%Y%m}", "Q": f"{t.year}Q{(t.month - 1) // 3 + 1}"}
    starts = {"A": START, "M": START + "01", "Q": START + "Q1"}
    out = {}
    for name, (table, cyc, item) in SERIES.items():
        out[name] = _to_series(_call(key, table, cyc, starts[cyc], ends[cyc], item), cyc)
        time.sleep(0.2)
    for name, (table, cyc, item) in OPTIONAL.items():
        try:
            out[name] = _to_series(_call(key, table, cyc, starts[cyc], ends[cyc], item), cyc)
        except EcosError as e:
            print(f"::warning::보조 자료 {name}: {e}")
        time.sleep(0.2)
    out["flash"], warn = flash.collect(t)
    if warn:
        print(f"::warning::{warn}")
    out["flash_warn"] = warn
    table, cyc, item = FX_DAILY
    s = f"{t - dt.timedelta(days=100):%Y%m%d}"
    out["fx_d"] = _to_series(_call(key, table, cyc, s, f"{t:%Y%m%d}", item), cyc)
    return out
