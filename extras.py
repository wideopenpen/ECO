"""본 추정에 쓰지 않는 보조 화면의 계산과 그림. 자료가 없으면 해당 칸만 비운다."""
import datetime as dt
from html import escape

import numpy as np
import pandas as pd

from charts import Plot, signed
from model import damp_extend, ols, q_growth  # noqa: F401

EMPTY = '<p class="empty">한국은행에서 이 자료를 받지 못했습니다. 다음 갱신 때 다시 시도합니다.</p>'


def qn(q):
    return f"{q.year}년 {q.quarter}분기"


def qs(q):
    return f"'{q.year % 100:02d} {q.quarter}Q"


def has(raw, *keys):
    return all(k in raw and len(raw[k]) for k in keys)


# ---------- 실질 GNI ----------
def gni_real(raw, r):
    if not has(raw, "gni_real"):
        return EMPTY
    g, y = raw["gni_real"], r["yoy"]["real"]
    gy = (g.pct_change(4) * 100).dropna()
    m = r["monthly"]
    tot = m["px_krw"] / m["pm_krw"]
    tq = tot.groupby(tot.index.asfreq("Q")).mean()
    ty = (tq.pct_change(4) * 100).dropna()
    d = pd.DataFrame({"gap": gy - y, "tot": ty}).dropna()
    b, r2 = ols(d.gap.to_numpy(), d[["tot"]].to_numpy())
    qs_all = [q for q in y.index if q >= pd.Period("2021Q1", "Q") and q <= pd.Period(f'{r["year"]}Q4', "Q")]
    v = {q: gy.get(q, y[q] + b[0] + b[1] * ty[q]) for q in qs_all}
    first = next((i for i, q in enumerate(qs_all) if q not in gy.index), len(qs_all))
    vals = list(v.values()) + [y[q] for q in qs_all]
    p = Plot(760, 270, min(vals + [0]), max(vals) * 1.05, len(qs_all), "실질 GDP와 실질 GNI", pad=(14, 76, 28, 40))
    gdp_first = next((i for i, q in enumerate(qs_all) if q >= r["target"]), len(qs_all))
    lab = []
    for ser, cls, nm, f in [([y[q] for q in qs_all], "a", "GDP", gdp_first), (list(v.values()), "b", "GNI", first)]:
        pts = list(enumerate(ser))
        p.line(pts[:f], cls)
        if f < len(pts):
            p.line(pts[max(f - 1, 0):], cls + " est")
        p.dot(len(pts) - 1, ser[-1], cls)
        lab.append((len(pts) - 1, ser[-1], f"{nm} {ser[-1]:.1f}"))
    p.ends(lab)
    for i, q in enumerate(qs_all):
        if q.quarter == 1:
            p.xlab(i, str(q.year))
    p.hits([f"{qn(q)}\n실질 GDP {y[q]:+.1f}%\n실질 GNI {v[q]:+.1f}%{'' if q in gy.index else ' (추정)'}" for q in qs_all])
    lv = g.copy()
    for q in qs_all:
        if q not in lv.index:
            lv[q] = lv[q - 4] * (1 + v[q] / 100)
    s = lambda yr: sum(lv[pd.Period(f"{yr}Q{i}", "Q")] for i in range(1, 5))
    an = (s(r["year"]) / s(r["year"] - 1) - 1) * 100
    gap = an - r["annual_real"]
    t = (f'<p>{r["year"]}년 실질 GNI는 <b>{an:.1f}%</b> 늘 것으로 추정됩니다. 실질 GDP보다 {abs(gap):.1f}%p '
         f'{"높습니다" if gap > 0 else "낮습니다"}. 이 차이는 교역조건(수출가격과 수입가격의 상대적 움직임)과 해외에서 번 순소득에서 생깁니다.</p>'
         f'<p class="sub">미발표 분기는 교역조건(수출물가÷수입물가) 변화로 추정했습니다. 설명력 R² {r2:.2f}</p>')
    return p.svg() + t


# ---------- 지출 항목 ----------
EXP = [("민간소비", "e_pc"), ("정부소비", "e_gc"), ("건설투자", "e_ci"), ("설비투자", "e_fi"), ("지식재산투자", "e_ip"),
       ("순수출", "e_nx"), ("재고·오차", None)]


def expend(raw):
    keys = [k for _, k in EXP if k] + ["e_gdp"]
    if not has(raw, *keys):
        return EMPTY
    idx = raw["e_gdp"].index[-6:]
    rows = ""
    mx = max(abs(raw[k][q]) for k in keys[:-1] for q in idx) or 1

    def cell(v):
        c = "var(--a)" if v > 0 else "var(--b)"
        return (f'<td style="background:color-mix(in srgb,{c} {min(abs(v) / mx, 1) * 45:.0f}%,transparent)">{signed(v)}</td>')
    for nm, k in EXP:
        v = [raw[k][q] if k else round(raw["e_gdp"][q] - sum(raw[x][q] for x in keys[:-1]), 1) for q in idx]
        rows += f"<tr><td>{nm}</td>{''.join(cell(x) for x in v)}</tr>"
    tot = "".join(f"<td>{signed(raw['e_gdp'][q])}</td>" for q in idx)
    big = max(((nm, raw[k][idx[-1]]) for nm, k in EXP if k), key=lambda x: abs(x[1]))
    return (f'<p>{qn(idx[-1])}에 가장 크게 움직인 항목은 <b>{big[0]}</b>({signed(big[1])}%p)입니다.</p>'
            f'<div class="tw"><table><tr><th>%p</th>{"".join(f"<th>{qs(q)}</th>" for q in idx)}</tr>{rows}'
            f'<tr class="tot"><td>GDP 전기비</td>{tot}</tr></table></div>'
            '<p class="sub">한국은행 발표치만 실었습니다. 지출 항목은 월간 지표의 설명력이 약해 미발표 분기를 추정하지 않습니다.</p>')


# ---------- 분배 ----------
def income(raw, r):
    if not has(raw, "i_w", "i_s", "i_t", "i_y"):
        return EMPTY
    w, s, t, y = raw["i_w"], raw["i_s"], raw["i_t"], raw["i_y"]
    idx = y.index[-8:]
    c = {k: (x.diff(4) / y.shift(4) * 100) for k, x in [("w", w), ("s", s), ("t", t)]}
    hi = max(sum(max(c[k][q], 0) for k in c) for q in idx)
    lo = min(sum(min(c[k][q], 0) for k in c) for q in idx)
    p = Plot(760, 270, min(lo, 0), hi * 1.1, len(idx), "명목 GDP 증가의 소득별 기여도", pad=(20, 12, 28, 40))
    tips = []
    for i, q in enumerate(idx):
        p.stack(i, [(c["w"][q], "a"), (c["s"][q], "b"), (c["t"][q], "n")], 44)
        tot = (y[q] / y[q - 4] - 1) * 100
        p.text(i, max(sum(max(c[k][q], 0) for k in c), 0), signed(tot))
        p.xlab(i, qs(q))
        tips.append(f'{qn(q)}\n명목 GDP {tot:+.1f}%\n임금 등 피용자보수 {c["w"][q]:+.1f}%p\n기업 등 영업잉여 {c["s"][q]:+.1f}%p\n세금 {c["t"][q]:+.1f}%p')
    p.hits(tips)
    q = idx[-1]
    g = lambda x: (x[q] / x[q - 4] - 1) * 100
    o = ('<div class="key"><span><i></i>피용자보수(임금)</span><span><i class="kb"></i>영업잉여(기업·자영업)</span><span><i class="kn"></i>순생산·수입세</span></div>'
         f'<div class="scroll">{p.svg()}</div><p>{qn(q)} 피용자보수는 1년 전보다 <b>{g(w):.1f}%</b>, 영업잉여는 <b>{g(s):.1f}%</b> 변했습니다.</p>')
    ls = labor_share(raw, r)
    return o + (ls or "")


def labor_share_est(raw, r):
    """올해 노동소득분배율 추정치. 노동소득분배율 = 피용자보수 ÷ (피용자보수 + 순영업잉여). 순영업잉여 = 총영업잉여 − 고정자본소모"""
    if not has(raw, "ls"):
        return None
    ls, yr = raw["ls"], r["year"]
    if yr - 1 not in ls.index or yr - 2 not in ls.index:
        return None
    ann = lambda x, k: sum(x[pd.Period(f"{k}Q{i}", "Q")] for i in range(1, 5))
    w, t, s = raw["i_w"].copy(), raw["i_t"].copy(), raw["i_s"]
    end = pd.Period(f"{yr}Q4", "Q")
    gw = (w.iloc[-1] / w.iloc[-5]) ** .25
    tr = (t.iloc[-4:].sum() / raw["i_y"].iloc[-4:].sum())
    L = r["nom_level"]
    for q in pd.period_range(w.index[-1] + 1, end, freq="Q"):
        w[q] = w[q - 1] * gw
        t[q] = L[q] * tr
    dep = {}
    for k in (yr - 2, yr - 1):
        W = ann(w, k)
        dep[k] = ann(s, k) - (W / (ls[k] / 100) - W)
    dep_now = dep[yr - 1] * dep[yr - 1] / dep[yr - 2]
    W = ann(w, yr)
    S = ann(L, yr) - W - ann(t, yr) - dep_now
    return W / (W + S) * 100


def labor_share(raw, r):
    est = labor_share_est(raw, r)
    if est is None:
        return None
    ls, yr = raw["ls"], r["year"]
    h = ls.iloc[-11:]
    lab, val = [*map(int, h.index), yr], [*h, est]
    p = Plot(760, 210, min(val) - 3, max(val) + 2, len(val), "노동소득분배율", pad=(20, 14, 28, 40), grid=4)
    p.line(list(enumerate(val))[:-1], "a")
    p.line(list(enumerate(val))[-2:], "a est")
    for i in (0, len(val) - 2, len(val) - 1):
        p.dot(i, val[i], "a")
        p.text(i, val[i], f"{val[i]:.1f}", dy=-10)
    for i, k in enumerate(lab):
        p.xlab(i, str(k))
    p.hits([f'{k}년 {"추정" if k == yr else "발표"}\n{v:.1f}%' for k, v in zip(lab, val)])
    return (f'<h3>노동소득분배율, %</h3><p class="sub">국민소득 중 노동의 몫. 점선은 추정</p><div class="scroll">{p.svg()}</div>'
            f'<p>{yr}년은 <b>{est:.1f}%</b>로 추정됩니다({yr - 1}년 {ls[yr - 1]:.1f}%). '
            '남은 분기 임금은 최근 1년 흐름, 고정자본소모는 전년 증가율이 이어진다고 가정한 근사치입니다.</p>')


# ---------- 경상수지 ----------
def current_account(raw):
    if not has(raw, "ca_kr", "ca_cn", "ca_de", "ca_jp"):
        return EMPTY
    kr, cn, dj = raw["ca_kr"] / 100, raw["ca_cn"] / 100, (raw["ca_de"] + raw["ca_jp"]).dropna() / 100
    idx = kr.index[-10:]
    ser = [("한국", "a", kr), ("중국", "b", cn), ("독일+일본", "n", dj)]
    v = [x[q] for _, _, x in ser for q in idx if q in x.index]
    p = Plot(760, 270, min(v + [0]), max(v) * 1.05, len(idx), "분기 경상수지", pad=(14, 84, 28, 48))
    ends = []
    for nm, cls, x in ser:
        pts = [(i, x[q]) for i, q in enumerate(idx) if q in x.index]
        p.line(pts, cls)
        p.dot(*pts[-1], cls)
        ends.append((pts[-1], nm))
    p.ends([(i, val, f"{nm} {val:,.0f}") for (i, val), nm in ends])
    for i, q in enumerate(idx):
        if q.quarter in (1, 3):
            p.xlab(i, qs(q))
    p.hits([f"{qn(q)}, 억달러\n" + "\n".join(f"{nm} {x[q]:,.0f}" for nm, _, x in ser if q in x.index) for q in idx])
    o = f'<div class="scroll">{p.svg()}</div>'
    if has(raw, "ca_m"):
        m = raw["ca_m"] / 100
        l = m.index[-1]
        f = lambda y: sum(m[pd.Period(year=y, month=k, freq="M")] for k in range(1, l.month + 1))
        now, bef = f(l.year), f(l.year - 1)
        o += f'<p>한국의 {l.year}년 1~{l.month}월 누적 흑자는 <b>{now:,.0f}억달러</b>입니다(전년 같은 기간 {bef:,.0f}억달러).</p>'
    return o


# ---------- 반도체 ----------
def semi(raw, r):
    if not has(raw, "semi_vol"):
        return EMPTY
    v, px = raw["semi_vol"], raw["px_semi"]
    vy, py = (v.pct_change(12) * 100).dropna(), (px.pct_change(12) * 100).dropna()
    idx = list(vy.index.intersection(py.index)[-23:])
    a, b = [vy[m] for m in idx], [py[m] for m in idx]
    note, est = "", False
    m1 = idx[-1] + 1
    f = [x for x in raw.get("flash", []) if x["month"] == str(m1) and x["items"] and x["yoy"] is not None]
    it = next((x for x in (f[-1]["items"] if f else []) if x[0] == "반도체"), None)
    if it:
        adj = (1 + f[-1]["daily"] / 100) / (1 + f[-1]["yoy"] / 100)
        pe = damp_extend(px, m1)[m1] / px[m1 - 12]
        ve = (1 + it[2] / 100) * adj / pe
        idx, a, b, est = idx + [m1], a + [(ve - 1) * 100], b + [(pe - 1) * 100], True
        note = (f'<p class="sub">{m1.month}월은 관세청 속보(1~{f[-1]["days"]}일 수출액 {signed(it[2])}%)를 조업일수로 고치고, '
                "가격은 최근 추세를 이어 붙여 나눈 추정입니다.</p>")
    p = Plot(760, 270, min(a + b + [0]), max(a + b) * 1.05, len(idx), "반도체 수출 물량과 단가", pad=(14, 76, 28, 44))
    lab = []
    for ser, cls, nm in [(a, "a", "물량"), (b, "b", "단가")]:
        pts = list(enumerate(ser))
        p.line(pts[:-1] if est else pts, cls)
        if est:
            p.line(pts[-2:], cls + " est")
        p.dot(len(pts) - 1, ser[-1], cls)
        lab.append((len(pts) - 1, ser[-1], f"{nm} {signed(ser[-1], 0)}"))
    p.ends(lab)
    for i, m in enumerate(idx):
        if m.month in (1, 7):
            p.xlab(i, f"'{m.year % 100:02d}.{m.month}")
    p.hits([f"{m.year}년 {m.month}월{' (추정)' if est and m == idx[-1] else ''}\n물량 {x:+.0f}%\n단가 {z:+.0f}%" for m, x, z in zip(idx, a, b)])
    return (f'<div class="scroll">{p.svg()}</div><p>단가가 올라 늘어난 수출액은 실질성장률에 거의 잡히지 않고 명목성장률에 들어갑니다. '
            f"물량과 단가의 차이가 클수록 실질과 명목의 간격도 벌어집니다.</p>{note}")


def items(raw):
    f = [x for x in raw.get("flash", []) if x["items"] and x["amount"]]
    if not f:
        return '<p class="empty">관세청 속보를 아직 받지 못했습니다. 품목별 표는 속보가 들어오면 나타납니다.</p>'
    f = f[-1]
    base = f["amount"] / (1 + f["yoy"] / 100)
    y, m = f["month"].split("-")
    per = f"{y}년 {int(m)}월" + ("" if f["days"] > 20 else f' 1~{f["days"]}일')
    rows, rest_n, rest_b = "", f["amount"], base
    for nm, amt, g in f["items"]:
        amt /= 100
        prev = amt / (1 + g / 100)
        rest_n, rest_b = rest_n - amt, rest_b - prev
        rows += (f'<tr><td>{escape(nm)}</td><td>{amt:,.1f}</td><td>{signed(g)}</td><td>{amt / f["amount"] * 100:.1f}</td>'
                 f'<td>{signed((amt - prev) / base * 100)}</td></tr>')
    rows += (f'<tr><td>기타</td><td>{rest_n:,.1f}</td><td>{signed((rest_n / rest_b - 1) * 100)}</td><td>{rest_n / f["amount"] * 100:.1f}</td>'
             f'<td>{signed((rest_n - rest_b) / base * 100)}</td></tr>')
    s = next((x for x in f["items"] if x[0] == "반도체"), None)
    ex = ""
    if s:
        sn, sb = s[1] / 100, s[1] / 100 / (1 + s[2] / 100)
        ex = (f'<p>{per} 수출은 {f["amount"]:,.0f}억달러로 1년 전보다 <b>{signed(f["yoy"])}%</b> 변했습니다. '
              f'반도체를 빼면 <b>{signed(((f["amount"] - sn) / (base - sb) - 1) * 100)}%</b>입니다.</p>')
    return (ex + '<div class="tw"><table><tr><th>품목</th><th>억달러</th><th>전년비 %</th><th>비중 %</th><th>기여도 %p</th></tr>'
            f'{rows}<tr class="tot"><td>합계</td><td>{f["amount"]:,.0f}</td><td>{signed(f["yoy"])}</td><td>100</td><td>{signed(f["yoy"])}</td></tr></table></div>'
            f'<p class="sub">관세청 {per} 잠정치. 조업일수를 고려한 하루 평균 수출은 {signed(f["daily"])}%</p>')


# ---------- 발표 일정 ----------
def calendar(today):
    """통상 발표일로 계산한 예상 일정"""
    ev = []
    for k in range(0, 4):
        m = pd.Period(today, "M") + k
        p = m - 1
        d = lambda x: dt.date(m.year, m.month, min(x, m.days_in_month))
        ev += [(d(1), f"{p.month}월 수출입(관세청 월간)", "수출"), (d(2), f"{p.month}월 소비자물가", "물가"),
               (d(11), f"{m.month}월 1~10일 수출입 속보", "수출"), (d(21), f"{m.month}월 1~20일 수출입 속보", "수출"),
               (d(15), f"{p.month}월 수출입물가·물량지수", "수출·물가"),
               (d(30), f"{p.month}월 산업활동동향", "생산")]
        if m.month in (1, 4, 7, 10):
            q = m.asfreq("Q") - 1
            ev.append((d(25), f"{q.quarter}분기 GDP 속보", "<b>GDP</b>"))
        if m.month in (3, 6, 9, 12):
            q = m.asfreq("Q") - 1
            ev.append((d(5), f"{q.quarter}분기 국민소득 잠정", "<b>GDP·GNI</b>"))
    fix = []
    for a, b, c in ev:
        while a.weekday() > 4 or (a.month, a.day) == (1, 1):
            a += dt.timedelta(days=1)
        if a > today:
            fix.append((a, b, c))
    fix.sort(key=lambda e: e[0])
    rows = "".join(f'<tr><td>{a.month}/{a.day}({"월화수목금토일"[a.weekday()]})</td><td>{b}</td><td>{c}</td></tr>' for a, b, c in fix[:8])
    return ('<div class="tw"><table class="cal"><tr><th>예상일</th><th>자료</th><th>영향</th></tr>' + rows + "</table></div>"
            '<p class="sub">통상 발표일로 계산한 날짜라 실제와 며칠 다를 수 있습니다. 공휴일은 새해 첫날만 반영했습니다.</p>')


# ---------- 변동 요인 ----------
def why(state, r, label):
    prev = state.get("prev") if state else None
    if not prev or prev.get("target") != str(r["target"]):
        return '<p class="empty">같은 분기를 두 번 이상 추정하면, 직전 갱신과 비교해 어떤 지표가 숫자를 움직였는지 여기에 풀어 씁니다.</p>'
    d = {k: r["contrib"][k] - prev["contrib"].get(k, 0) for k in r["contrib"]}
    tot = sum(d.values())
    top = [(k, v) for k, v in sorted(d.items(), key=lambda x: -abs(x[1])) if abs(v) >= .005][:3]
    a = dt.date.fromisoformat(prev["date"])
    q = f'{r["target"].quarter}분기'
    if not top:
        return f"<p>{a.month}월 {a.day}일 이후 {q} 추정치는 거의 움직이지 않았습니다.</p>"
    s = ", ".join(f"{label[k]} {signed(v, 2)}%p" for k, v in top)
    mv = "올랐습니다" if tot > .005 else "내렸습니다" if tot < -.005 else "제자리입니다"
    return (f'<p>{a.month}월 {a.day}일보다 {q} 추정치가 <b>{signed(tot, 2)}%p</b> {mv}. 크게 움직인 지표는 {s}입니다.</p>')
