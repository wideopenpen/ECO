"""수집 → 추정 → 기록 → site/index.html 생성.

python build.py          실제 자료 (ECOS_API_KEY 필요)
python build.py --demo   가상 자료로 화면만 확인 (demo/index.html)
"""
import csv
import datetime as dt
import json
import sys
from html import escape
from pathlib import Path
from string import Template

import numpy as np
import pandas as pd

import config as C
import extras as X
import fetch_data
import implications
import model
from charts import Plot, signed

ROOT = Path(__file__).parent
HIST, STATE = ROOT / "data/history.csv", ROOT / "data/state.json"
FIELDS = ["date", "target", "qoq", "band", "year", "real", "nom", "news"]


# ---------- 기록 ----------
def load_state():
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def news_since(raw, first):
    now = {k: str(s.index[-1]) for k, s in raw.items() if k in C.LABEL}
    now.update({"flash": f'{raw["flash"][-1]["month"]}/{raw["flash"][-1]["days"]}'} if raw.get("flash") else {})
    old = load_state()
    old = old.get("last", old)               # 예전 형식도 읽는다
    new = [C.LABEL.get(k, "관세청 수출 속보") for k in now if old.get(k) != now[k]]
    return now, ("첫 추정" if first else " · ".join(new) or "새 발표 없음")


def update_history(r, raw):
    rows = list(csv.DictReader(HIST.open(encoding="utf-8"))) if HIST.exists() else []
    state, news = news_since(raw, not rows)
    today = str(r["today"])
    if rows and rows[-1]["date"] == today:          # 같은 날은 한 줄로 합친다
        prev = rows.pop()["news"]
        if news == "새 발표 없음":
            news = prev
        elif prev not in ("새 발표 없음", news):
            news = f"{prev} · {news}"
    rows.append(dict(date=today, target=str(r["target"]), qoq=f'{r["qoq"]:.3f}', band=f'{r["qband"]:.3f}',
                     year=str(r["year"]), real=f'{r["annual_real"]:.3f}', nom=f'{r["annual_nom"]:.3f}', news=news))
    HIST.parent.mkdir(exist_ok=True)
    with HIST.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)
    old = load_state()
    prev = old.get("prev")
    if old.get("date") and old["date"] != today:
        prev = {k: old[k] for k in ("date", "target", "contrib")}
    st = dict(date=today, target=str(r["target"]), last=state, contrib=r["contrib"], prev=prev)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    return rows, st


# ---------- 표기 ----------
def qk(q, year=True):
    return (f"{q.year}년 " if year else "") + f"{q.quarter}분기"


def qs(q):
    return f"'{q.year % 100:02d} {q.quarter}Q"


def table(head, rows, cap="표로 보기"):
    h = "".join(f"<th>{escape(x)}</th>" for x in head)
    b = "".join("<tr>" + "".join(f"<td>{escape(str(x))}</td>" for x in row) + "</tr>" for row in rows)
    return f'<details><summary>{cap}</summary><div class="tw"><table><tr>{h}</tr>{b}</table></div></details>'


# ---------- 차트 ----------
def chart_history(hist, r):
    rows = [h for h in hist if h["year"] == str(r["year"])][-120:]
    if len(rows) < 2:
        return '<p class="empty">오늘 첫 추정을 기록했습니다. 다음 갱신부터 이 자리에 추정치가 어떻게 움직였는지 그려집니다.</p>'
    out = ""
    for key, name, cls in [("real", "실질성장률", "a"), ("nom", "명목성장률", "b")]:
        v = [float(h[key]) for h in rows]
        pad = max((max(v) - min(v)) * .25, .1)
        p = Plot(760, 190, min(v) - pad, max(v) + pad, len(v), f"{name} 추정치 변화", grid=4, pad=(14, 50, 28, 46))
        p.line(list(enumerate(v)), cls)
        p.dot(len(v) - 1, v[-1], cls)
        p.text(len(v) - 1, v[-1], f"{v[-1]:.2f}", dy=4, dx=9, anchor="start")
        for i in sorted({0, len(v) // 2, len(v) - 1}):
            d = dt.date.fromisoformat(rows[i]["date"])
            p.xlab(i, f"{d.month}/{d.day}")
        p.hits([f'{h["date"]}\n{name} {x:.2f}%\n{h["news"]}' for h, x in zip(rows, v)])
        out += f"<h3>{name}, 전년비 %</h3>{p.svg()}"
    t = [(h["date"], f'{float(h["real"]):.2f}', f'{float(h["nom"]):.2f}', h["news"]) for h in rows[::-1][:30]]
    return out + table(["갱신", "실질", "명목", "새로 반영"], t, "최근 갱신 내역")


def chart_long(r):
    y = r["yoy"][r["yoy"].index >= pd.Period("2019Q1", "Q")]
    y = y[y.index <= max(r["target"], pd.Period(f'{r["year"]}Q4', "Q"))]
    est = [i for i, q in enumerate(y.index) if q >= r["target"]]
    p = Plot(760, 300, min(y.min().min(), 0), y.max().max() * 1.05, len(y), "실질·명목 GDP 전년동기비", pad=(14, 62, 28, 40))
    tips, lab = [], []
    for k, (col, cls) in enumerate([("real", "a"), ("nom", "b")]):
        v = y[col].tolist()
        s = est[0]
        # 명목은 발표가 더 늦을 수 있어 그 구간부터 점선으로
        if col == "nom":
            s = min(s, next(i for i, q in enumerate(y.index) if q > r["nom_last"]))
        pts = [(s - 1, v[s - 1], v[s - 1])] if s else []
        for i in est:
            b = r["yoy_band"][y.index[i]][k]
            pts.append((i, v[i] - b, v[i] + b))
        p.area(pts, cls)
        p.line(list(enumerate(v))[:s], cls)
        p.line(list(enumerate(v))[max(s - 1, 0):], cls + " est")
        p.dot(len(v) - 1, v[-1], cls)
        lab.append((len(v) - 1, v[-1], ("실질 " if k == 0 else "명목 ") + f"{v[-1]:.1f}"))
    p.ends(lab)
    for i, q in enumerate(y.index):
        if q.quarter == 1:
            p.xlab(i, str(q.year))
        tips.append(f'{qk(q)}{" (추정 포함)" if i in est else ""}\n실질 {y.real.iloc[i]:+.1f}%\n명목 {y.nom.iloc[i]:+.1f}%')
    p.hits(tips)
    t = [(qk(q), f"{a:+.1f}", f"{b:+.1f}") for q, a, b in zip(y.index, y.real, y.nom)][::-1]
    return p.svg() + table(["분기", "실질", "명목"], t)


def chart_quarter(r):
    act = r["y_real"].iloc[-8:]
    est = {q: v for q, v in r["g_real"].items() if q <= max(r["target"], pd.Period(f'{r["year"]}Q4', "Q"))}
    allq = list(act.index) + list(est)
    hi = max([*act, *[v + r["band"][q] for q, v in est.items()]])
    lo = min([0, *act, *[v - r["band"][q] for q, v in est.items()]])
    p = Plot(760, 260, lo * 1.1, hi * 1.1, len(allq), "분기 실질 GDP 전기비", pad=(20, 12, 28, 40))
    tips = []
    for i, q in enumerate(allq):
        e = q in est
        v = est[q] if e else act[q]
        p.bar(i, v, "a hatch" if e else "a", 40)
        if e:
            b = r["band"][q]
            p.err(i, v - b, v + b)
            p.text(i, v + b if v >= 0 else v - b, signed(v), dy=-7 if v >= 0 else 16)
        else:
            p.text(i, v, signed(v), dy=-7 if v >= 0 else 16)
        p.xlab(i, qs(q))
        tips.append(f'{qk(q)} {"추정" if e else "발표"}\n전기비 {v:+.2f}%\n연율 {model.saar(v):+.1f}%'
                    + (f'\n오차범위 ±{r["band"][q]:.2f}%p' if e else ""))
    p.hits(tips)
    return p.svg()


def contrib_rows(r):
    items = [(k, v) for k, v in r["contrib"].items() if k != "const"] + [("const", r["contrib"]["const"])]
    m = max(abs(v) for _, v in items) or 1
    o = ""
    for k, v in items:
        w = abs(v) / m * 50
        left = 50 if v >= 0 else 50 - w
        o += (f'<div class="cr"><span>{C.LABEL[k]}</span><i><b class="{"pos" if v >= 0 else "neg"}" '
              f'style="left:{left:.1f}%;width:{w:.1f}%"></b></i><em>{signed(v, 2)}</em></div>')
    return o


def chart_monthly(r):
    out = ""
    for k in C.REAL_X:
        s = (r["monthly"][k].pct_change() * 100).dropna()
        s = s[: r["target"].asfreq("M", "end")].iloc[-15:]
        fl = {f["month"] for f in r["flash"]} if k == "expv" else set()
        m = max(abs(s).max(), .5) * 1.08
        p = Plot(370, 170, -m, m, len(s), C.LABEL[k], pad=(10, 6, 24, 36), grid=4)
        for i, (mth, v) in enumerate(s.items()):
            p.bar(i, v, "a hatch" if mth > r["last"][k] else "a", 14)
            if mth.month in (1, 4, 7, 10):
                p.xlab(i, f"'{mth.year % 100:02d}.{mth.month}" if mth.month == 1 else f"{mth.month}월")
        p.hits([f'{q.year}년 {q.month}월 {"관세청 속보 반영" if q in fl else "추정" if q > r["last"][k] else "실적"}\n전월비 {v:+.1f}%' for q, v in s.items()])
        l = r["last"][k]
        ex = f', {max(fl).month}월은 속보 반영' if fl else ""
        out += f'<figure><h3>{C.LABEL[k]}</h3><p class="sub">실적 {l.year}년 {l.month}월까지{ex}</p>{p.svg()}</figure>'
    return out


def chart_gni(r):
    g = r["gni"]
    h = g["hist"].iloc[-11:]
    lab = [int(y) for y in h.index] + [r["year"]]
    val = list(h) + [g["est"]]
    p = Plot(760, 230, 0, (g["est"] + g["band"]) * 1.08, len(val), "1인당 국민소득, 달러", pad=(22, 12, 28, 52), grid=4)
    tips = []
    for i, (y, v) in enumerate(zip(lab, val)):
        e = i == len(val) - 1
        p.bar(i, v, "a hatch" if e else "a", 38)
        if i in (0, len(val) - 2) or e:
            p.text(i, v, f"{v:,.0f}", dy=-8)
        p.xlab(i, str(y))
        tips.append(f'{y}년 {"추정" if e else "발표"}\n{v:,.0f}달러' + (f'\n범위 ±{g["band"]:,.0f}달러' if e else ""))
    p.hits(tips)
    since = "" if g["base"] == r["year"] - 1 else f'{g["base"]}년 이후 누적으로 '
    txt = (f'{since}명목성장이 {signed(g["nom"])}%, 환율이 {signed(g["fx"])}%, 인구 변화가 {signed(-g["pop"], 2)}% 영향을 줍니다. '
           f'평균 환율은 {g["base"]}년 {g["fx_0"]:,.0f}원, {r["year"]}년 {g["fx_y"]:,.0f}원으로 계산했습니다.')
    return p.svg() + f"<p>{txt}</p>"


def scen_table(r):
    b = r["scens"][0]
    o = ""
    for i, s in enumerate(r["scens"]):
        d = lambda k: "" if i == 0 else f'<small>{signed(s[k] - b[k], 2)}</small>'
        dg = "" if i == 0 else f'<small>{s["gni"] - b["gni"]:+,.0f}</small>'.replace("-", "−")
        o += (f'<tr{" class=base" if i == 0 else ""}><td>{escape(s["name"])}</td><td>{signed(s["qoq"], 2)}</td>'
              f'<td>{s["real"]:.2f}{d("real")}</td><td>{s["nom"]:.2f}{d("nom")}</td><td>{s["gni"]:,.0f}{dg}</td></tr>')
    q = f'{r["target"].quarter}분기'
    return (f'<div class="tw"><table class="scen"><tr><th>가정</th><th>{q} 전기비 %</th><th>연간 실질 %</th><th>연간 명목 %</th>'
            f'<th>1인당 소득, 달러</th></tr>{o}</table></div>')


def flash_note(r):
    if not r["flash"]:
        return '<p class="sub">이번 추정에는 관세청 수출 속보가 들어 있지 않습니다.</p>'
    f = r["flash"][-1]
    per = f'{f["month"].month}월' + ("" if f["days"] > 20 else f' 1~{f["days"]}일')
    return (f'<p>관세청 {per} 속보를 반영했습니다. 하루 평균 수출액 증가율 {signed(f["daily"])}%에서 가격 상승분 {signed(f["price"])}%를 덜어내 '
            f'{f["month"].month}월 물량을 전년비 {signed(f["vol"])}%로 보았고, 이 때문에 추정치가 <b>{signed(r["flash_effect"], 2)}%p</b> 달라졌습니다.</p>')


def alerts(r):
    if not r["late"]:
        return ""
    t = ", ".join(f'{C.LABEL[k]} {p.year}년 ' + (f"{p.quarter}분기" if k.startswith("gdp") else f"{p.month}월")
                  for k, p in r["late"])
    return ('<div class="wrap"><p class="warn"><b>자료 지연</b> 통상 발표 시기가 지났지만 아직 들어오지 않은 자료가 있습니다: '
            f"{t}. 이 부분은 추정으로 채웠습니다.</p></div>")


def accuracy(r, hist):
    bt = r["backtest"]
    rows = [(f"{k}개월" + (" ← 지금" if k == r["known"] else ""), f'{v["real"]:.2f}', f'{v["real3y"]:.2f}', f'{v["band"]:.2f}', f'{v["defl"]:.2f}')
            for k, v in bt["table"].items()]
    h = "".join(f"<th>{x}</th>" for x in ["확보한 월간 실적", "실질 전체", "실질 최근 3년", "적용 오차범위", "디플레이터"])
    b = "".join("<tr>" + "".join(f"<td>{x}</td>" for x in row) + "</tr>" for row in rows)
    worst = bt["table"][r["known"]]["real"]
    ratio = (1 - worst / bt["ar1"]) * 100
    verdict = (f"월간 지표를 쓴 지금 단계의 오차는 {worst:.2f}%p로, 과거 GDP만으로 단순 예측했을 때({bt['ar1']:.2f}%p)보다 "
               + (f"{ratio:.0f}% 작습니다." if ratio > 0 else f"{-ratio:.0f}% 큽니다. 단순 예측보다 나은 점이 없으니 숫자를 조심해서 읽어야 합니다."))
    o = f'<p>{verdict}</p><div class="tw"><table><tr>{h}</tr>{b}</table></div>'
    o += (f'<p class="sub">{bt["start"]}~{bt["end"]} 중 코로나 영향 분기를 뺀 {bt["n"]}개 분기를 다시 추정한 평균제곱근오차, 전기비 %p. '
          "지금의 개정된 통계를 쓰므로 실제 실시간 오차보다 작게 나옵니다.</p>")
    final = {h["target"]: h for h in hist}
    done = [(q, h) for q, h in final.items() if pd.Period(q, "Q") in r["y_real"].index]
    if done:
        t = "".join(f'<tr><td>{qk(pd.Period(q, "Q"))}</td><td>{float(h["qoq"]):+.2f}</td><td>{r["y_real"][pd.Period(q, "Q")]:+.2f}</td>'
                    f'<td>{float(h["qoq"]) - r["y_real"][pd.Period(q, "Q")]:+.2f}</td></tr>' for q, h in done[::-1])
        o += ('<h3>실제 발표치와 비교</h3><div class="tw"><table><tr><th>분기</th><th>발표 전 마지막 추정</th><th>한은(현재 통계)</th><th>차이</th></tr>'
              + t + "</table></div>")
    return o


def method(r):
    f = lambda c: " ".join([f'{c["const"]:.2f}'] + [f'{"+" if v >= 0 else "−"} {abs(v):.2f}×{C.LABEL[k]}' for k, v in c.items() if k != "const"])
    bt = r["backtest"]
    how = ("반도체와 나머지로 나눠 최근 3개월 추세를 달마다 70%로 줄이며 연장합니다" if bt["split"]
           else "총지수의 최근 흐름(AR(2))으로 연장합니다")
    px = (f"수출물가는 {how}. 과거 디플레이터 추정 오차를 비교하면 나눴을 때 {bt['d_split']:.2f}%p, "
          f"나누지 않았을 때 {bt['d_all']:.2f}%p이며, 실행할 때마다 오차가 작은 쪽을 씁니다.")
    return f"""
<h3>실질성장률</h3><p class="eq">전기비 = {f(r["coef_r"])}</p>
<p>각 지표의 분기 증가율로 GDP 전기비를 설명하는 회귀식입니다. 표본 {r["sample"][0]}~{r["sample"][1]}, 2020년 제외, R² {r["r2r"]:.2f}. 실행할 때마다 다시 추정합니다.</p>
<h3>명목성장률</h3><p class="eq">디플레이터 전기비 = {f(r["coef_d"])}</p>
<p>실질 추정치에 GDP 디플레이터 추정치를 곱해 구합니다. R² {r["r2d"]:.2f}.</p>
<h3>아직 발표되지 않은 달</h3>
<p>지표별 최근 흐름(AR(2))으로 채웁니다. 원화 수출입물가는 달러 가격에 실제 환율을 곱하고, 오지 않은 달의 환율은 최근 5영업일 평균으로 둡니다.</p>
<p>{px}</p>
<h3>1인당 국민소득</h3><p>마지막 발표치에 명목 GDP 성장률, 인구, 연평균 환율 변화를 곱합니다. 국민소득이 GDP와 같은 속도로 는다고 가정했고, 범위에는 앞으로의 환율 변동이 들어 있지 않습니다.</p>
<h3>시나리오</h3><p>한 가지 가정만 바꾸고 나머지는 모형 추정을 유지한 단순 계산입니다. 전망이 아닙니다.</p>
<h3>관세청 수출 속보</h3><p>하루 평균 수출액 증가율을 수출물가(달러) 상승률로 나눠 물량으로 바꿉니다. 10일치는 50%, 20일치는 80%, 월간은 100% 반영하고 나머지는 직전 달 흐름으로 둡니다. 과거 속보로 따로 검증한 비중은 아니며, 오차범위에도 속보 효과를 반영하지 않았습니다.</p>
<h3>수출물량</h3><p>원계열이라 조업일수와 계절 영향을 자체적으로 걷어냈습니다. 한국은행 공식 계절조정 자료가 아닙니다.</p>
<h3>연간 성장률</h3><p>계절조정 분기 수준을 이어 붙여 계산합니다. 한국은행 연간 공식치(원계열)와 0.1%p 안팎 다를 수 있습니다.</p>
<h3>오차범위</h3><p>과거 추정 오차(전체와 최근 3년 중 큰 값)에 {model.BAND_SCALE}를 곱했습니다. 확률이 보장된 신뢰구간이 아닙니다.</p>"""


def render(r, hist, demo, raw, state):
    lo = lambda v, b: f"{round(v - b, 1) + 0:.1f} ~ {round(v + b, 1) + 0:.1f}%".replace("-", "−")
    mv = ""
    same = [h for h in hist if h["year"] == str(r["year"])]
    if len(same) > 1:
        d = float(same[-1]["real"]) - float(same[-2]["real"])
        mv = "직전 갱신과 같음" if abs(d) < .005 else f"직전 갱신보다 {signed(d, 2)}%p"
    t = r["today"]
    return Template((ROOT / "template.html").read_text(encoding="utf-8")).substitute(
        title=escape(C.SITE_TITLE), subtitle=escape(C.SITE_SUBTITLE),
        author=f"<p>만든 이 {escape(C.AUTHOR)}</p>" if C.AUTHOR else "",
        demo='<p class="demo">화면 확인용 가상 자료입니다. 아래 숫자는 실제 경제와 무관합니다.</p>' if demo else "",
        date=f"{t.year}년 {t.month}월 {t.day}일 갱신", year=r["year"], prev=r["year"] - 1,
        real=f'{r["annual_real"]:.1f}'.replace("-", "−"), nom=f'{r["annual_nom"]:.1f}'.replace("-", "−"),
        real_rng=lo(r["annual_real"], r["band_real"]), nom_rng=lo(r["annual_nom"], r["band_nom"]),
        prev_real=f'{r["prev_real"]:.1f}'.replace("-", "−"), prev_nom=f'{r["prev_nom"]:.1f}'.replace("-", "−"), move=mv,
        tq=qk(r["target"]), qoq=signed(r["qoq"], 2), qband=f'{r["qband"]:.2f}', saar=signed(model.saar(r["qoq"])),
        gni=f'{r["gni"]["est"]:,.0f}', gni_rng=f'{r["gni"]["est"] - r["gni"]["band"]:,.0f} ~ {r["gni"]["est"] + r["gni"]["band"]:,.0f}달러',
        gni_prev=f'{r["gni"]["base"]}년 {r["gni"]["hist"].iloc[-1]:,.0f}달러', c_gni=chart_gni(r), scen=scen_table(r),
        why=X.why(state, r, C.LABEL), flash=flash_note(r), cal=X.calendar(t), gnireal=X.gni_real(raw, r),
        expend=X.expend(raw), income=X.income(raw, r), ca=X.current_account(raw), semi=X.semi(raw, r), items=X.items(raw),
        alerts=alerts(r), iso=str(t), tqs=f'{r["target"].quarter}분기',
        known=r["known"], last_q=qk(r["y_real"].index[-1]), last_v=signed(r["y_real"].iloc[-1]),
        c_quarter=chart_quarter(r), contrib=contrib_rows(r), c_hist=chart_history(hist, r), c_long=chart_long(r),
        c_month=chart_monthly(r), accuracy=accuracy(r, hist), method=method(r))


# ---------- 가상 자료 ----------
def growth_round(s):
    return (s.pct_change() * 100).dropna().round(1)


def demo_raw(today):
    rng = np.random.default_rng(7)
    M = pd.period_range("2005-01", pd.Period(today, "M") - 1, freq="M")
    walk = lambda mu, sd, idx=M: pd.Series(100 * np.exp(np.cumsum(rng.normal(mu, sd, len(idx)))), idx)
    d = {"ip": walk(.0015, .012), "svc": walk(.002, .006), "con": walk(0, .025), "pub": walk(.002, .015)}
    sea = np.array([-.05, -.09, .05, .01, .02, .03, .01, -.02, .02, .03, .01, .02])
    trend = walk(.003, .02)
    d["expv"] = trend * np.exp(sea[M.month - 1])
    d["cpi"], d["px_usd"], d["pm_usd"] = walk(.0018, .002), walk(.001, .015), walk(.001, .018)
    d["px_semi"] = d["px_usd"] * walk(.0005, .02) / 100
    d["fx_m"] = walk(.0003, .015) * 11
    d["px_krw"], d["pm_krw"] = d["px_usd"] * d["fx_m"] / 1100, d["pm_usd"] * d["fx_m"] / 1100
    Q = lambda s: model.q_growth(s)
    n = lambda i: rng.normal(0, .35, len(i))
    g = .3 + .12 * Q(d["ip"]) + .3 * Q(d["svc"]) + .03 * Q(d["con"]) + .05 * Q(trend)
    f = .3 + .1 * Q(d["cpi"]) + .25 * Q(d["px_krw"]) - .15 * Q(d["pm_krw"])
    g, f = g + n(g), f + n(f)
    g, f = g[:pd.Period(today, "Q") - 1], f[:pd.Period(today, "Q") - 1]
    d["gdp_real"] = 300000 * (1 + g / 100).cumprod()
    d["gdp_nom"] = d["gdp_real"] * .8 * (1 + f / 100).cumprod()
    for k in ["ip", "svc", "con", "pub"]:
        d[k] = d[k].iloc[:-1]
    ys = range(2005, today.year)
    d["gni_pc"] = pd.Series(np.linspace(19000, 37000, len(ys)), list(ys))
    d["pop"] = pd.Series(51.7e6, list(range(2005, today.year + 1)))
    d["semi_vol"] = walk(.004, .03)
    d["gni_real"] = d["gdp_real"] * walk(0, .004, d["gdp_real"].index) / 100
    qi = d["gdp_real"].index
    for k in ["e_pc", "e_gc", "e_ci", "e_fi", "e_ip", "e_nx"]:
        d[k] = pd.Series(rng.normal(.1, .3, len(qi)).round(1), qi)
    d["e_gdp"] = growth_round(d["gdp_real"])
    d["i_y"] = d["gdp_nom"]
    d["i_w"], d["i_s"], d["i_t"] = d["gdp_nom"] * .48, d["gdp_nom"] * .43, d["gdp_nom"] * .09
    d["ls"] = pd.Series(np.linspace(61, 67, today.year - 2005), list(range(2005, today.year)))
    for k, v in [("ca_kr", 20000), ("ca_cn", 90000), ("ca_de", 60000), ("ca_jp", 45000)]:
        d[k] = pd.Series(v * (1 + rng.normal(0, .2, len(qi))), qi)
    d["ca_m"] = pd.Series(7000 + rng.normal(0, 2000, len(M)), M)
    d["flash"] = [dict(month=str(M[-1] + 1), days=20, amount=400.0, yoy=5.0, daily=8.0,
                       items=[["반도체", 12000.0, 12.0], ["승용차", 5000.0, -3.0], ["석유제품", 3000.0, 1.5]])]
    days = pd.bdate_range(pd.Timestamp(today) - pd.Timedelta(days=90), today)
    d["fx_d"] = pd.Series(d["fx_m"].iloc[-1], days)
    hist, v, w = [], 2.0, 4.0
    for i in range(30, 0, -1):
        v, w = v + rng.normal(0, .03), w + rng.normal(0, .08)
        hist.append(dict(date=str(today - dt.timedelta(days=i * 2)), target=str(pd.Period(today, "Q")), qoq="0.5", band="0.6",
                         year=str(today.year), real=f"{v:.3f}", nom=f"{w:.3f}", news="가상 자료"))
    return d, hist


def main():
    demo, today = "--demo" in sys.argv, fetch_data.today_kst()
    if demo:
        raw, hist = demo_raw(today)
        r = model.run(raw, today)
        state = dict(prev=dict(date=str(today - dt.timedelta(days=2)), target=str(r["target"]),
                               contrib={k: v * .9 for k, v in r["contrib"].items()}))
        hist.append(dict(hist[-1], date=str(today), real=str(r["annual_real"]), nom=str(r["annual_nom"])))
        for h in hist[:-1]:  # 그림이 이어지도록 평행이동
            h["real"] = str(float(h["real"]) - 2 + r["annual_real"])
            h["nom"] = str(float(h["nom"]) - 4 + r["annual_nom"])
    else:
        raw = fetch_data.fetch_all()
        r = model.run(raw, today)
        hist, state = update_history(r, raw)
    out = ROOT / ("demo" if demo else "site") / "index.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(render(r, hist, demo, raw, state), encoding="utf-8")
    try:                                            # 함의 페이지가 실패해도 본 화면은 올린다
        extra = implications.render(raw, r, C.SITE_TITLE, (ROOT / "template.html").read_text(encoding="utf-8"), demo)
    except Exception as e:
        extra = implications.FALLBACK
        print(f"::warning::함의 페이지를 만들지 못했습니다: {e!r}")
    (out.parent / "implications.html").write_text(extra, encoding="utf-8")
    print(f'{r["target"]} 전기비 {r["qoq"]:+.2f}% (±{r["qband"]:.2f}) · {r["year"]}년 실질 {r["annual_real"]:.2f}% 명목 {r["annual_nom"]:.2f}%')
    b = r["backtest"]
    print(f'1인당 국민소득 {r["gni"]["est"]:,.0f}달러 · 디플레이터 오차: 반도체 분리 {b["d_split"]:.2f}, 총지수 {b["d_all"]:.2f}')
    print("관세청 속보", r["flash"], f'효과 {r["flash_effect"]:+.2f}%p')
    for k, p in r["late"]:
        print(f"::warning::자료 지연 {C.LABEL[k]} {p}")
    print("실질 계수", {k: round(v, 3) for k, v in r["coef_r"].items()}, "R2", round(r["r2r"], 2))
    print("백테스트", {k: round(v["real"], 2) for k, v in r["backtest"]["table"].items()}, "AR(1)", round(r["backtest"]["ar1"], 2))


if __name__ == "__main__":
    main()
