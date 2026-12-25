"""월간 지표 → 분기 GDP 브리지 모형.

실질 전기비 = 상수 + Σ 계수 × 지표의 분기 증가율
디플레이터 전기비 = 상수 + Σ 계수 × 물가의 분기 증가율
명목 = 실질 × 디플레이터
"""
import holidays
import numpy as np
import pandas as pd
from statsmodels.tsa.seasonal import STL

from config import DEFL_X, DUE_DAYS, FLASH_WEIGHT, REAL_X, SEMI_WEIGHT

COVID = set(pd.period_range("2020Q1", "2020Q4", freq="Q"))
BACKTEST_FROM = pd.Period("2015Q1", "Q")
BAND_SCALE = 1.25  # 백테스트는 개정된 통계를 쓰므로 실제 오차보다 작게 나온다


# ---------- 기초 도구 ----------
def ols(y, X):
    A = np.column_stack([np.ones(len(X)), X])
    b, *_ = np.linalg.lstsq(A, y, rcond=None)
    e = y - A @ b
    return b, 1 - (e @ e) / ((y - y.mean()) @ (y - y.mean()))


def ar_extend(s, end, p=2):
    """로그 증가율 AR(p)로 월간 지수를 end까지 연장. 코로나 급변동은 잘라서 추정."""
    if s.index[-1] >= end:
        return s
    g = np.log(s).diff().dropna().to_numpy()[-180:]
    lo, hi = np.percentile(g, [2, 98])
    c = np.clip(g, lo, hi)
    X = np.column_stack([c[p - k - 1:len(c) - k - 1] for k in range(p)])
    b, _ = ols(c[p:], X)
    hist, lvl, new = list(c), float(np.log(s.iloc[-1])), {}
    for m in pd.period_range(s.index[-1] + 1, end, freq="M"):
        f = b[0] + sum(b[k + 1] * hist[-1 - k] for k in range(p))
        hist.append(f)
        lvl += f
        new[m] = np.exp(lvl)
    return pd.concat([s, pd.Series(new)])


def damp_extend(s, end, keep=0.7):
    """최근 3개월 평균 증가율을 달마다 70%로 줄이며 연장."""
    s = s.copy()
    g, lvl = np.log(s).diff().iloc[-3:].mean(), np.log(s.iloc[-1])
    for i, m in enumerate(pd.period_range(s.index[-1] + 1, end, freq="M"), 1):
        lvl += g * keep ** i
        s[m] = np.exp(lvl)
    return s


def px_split(px, semi, end, semi_shock=None):
    """수출물가(달러)를 반도체와 나머지로 나눠 따로 연장한 뒤 다시 합친다."""
    w = SEMI_WEIGHT
    base = min(px.index[-1], semi.index[-1])
    p, s = px[:base].iloc[-12:], semi[:base].iloc[-12:]
    se, oe = damp_extend(s, end), damp_extend((p - w * s) / (1 - w), end)
    if semi_shock is not None:
        se[se.index > base] = s.iloc[-1] * (1 + semi_shock)
    tot = w * se + (1 - w) * oe
    return pd.concat([px, tot[tot.index > px.index[-1]]])


def apply_flash(sa, px, flash):
    """관세청 속보로 수출물량의 다음 달을 채운다.

    물량 증가율 = 일평균 수출액 증가율 ÷ 수출물가(달러) 상승률.
    남은 기간은 직전 달의 물량 증가율이 이어진다고 보고 섞는다.
    """
    s, used = sa.copy(), []
    while True:
        m = s.index[-1] + 1
        f = [x for x in flash if x["month"] == str(m)]
        if not f or m not in px.index:
            return s, used
        f = max(f, key=lambda x: x["days"])
        v = (1 + f["daily"] / 100) / (px[m] / px[m - 12]) - 1
        if abs(v) > 1:                       # 비정상 값은 버린다
            return s, used
        prev = s[m - 1] / s[m - 13] - 1
        w = 1.0 if f["days"] > 20 else FLASH_WEIGHT.get(f["days"], 0.5)
        g = w * v + (1 - w) * prev
        s[m] = s[m - 12] * (1 + g)
        used.append(dict(month=m, days=f["days"], daily=f["daily"], price=(px[m] / px[m - 12] - 1) * 100, vol=g * 100))


def to_krw(krw, usd, fx, end):
    """원화 물가의 미발표 달 = 마지막 실적 × 달러 가격 변화 × 환율 변화"""
    k, b = krw.copy(), krw.index[-1]
    for m in pd.period_range(b + 1, end, freq="M"):
        k[m] = k[b] * (usd[m] / usd[b]) * (fx[m] / fx[b])
    return k


def workdays(idx):
    kr = holidays.country_holidays("KR", years=range(idx[0].year, idx[-1].year + 1))
    out = []
    for m in idx:
        days = pd.date_range(m.start_time, m.end_time.normalize())
        out.append(sum((1 if d.weekday() < 5 else .5) for d in days
                       if d.weekday() < 6 and d.date() not in kr))
    return pd.Series(out, idx, dtype=float)


def seasonal_adjust(s):
    """수출물량: 조업일수 효과를 회귀로 걷어내고 STL로 계절성을 뺀다."""
    ls, lw = np.log(s), np.log(workdays(s.index))
    yy = pd.DataFrame({"y": ls.diff(12), "w": lw.diff(12)}).dropna()
    b, _ = ols(yy.y.to_numpy(), yy[["w"]].to_numpy())
    beta = float(np.clip(b[1], 0, 1.2))
    adj = ls - beta * (lw - lw.mean())
    adj.index = adj.index.to_timestamp()
    out = adj - STL(adj, period=12, robust=True).fit().seasonal
    return pd.Series(np.exp(out.to_numpy()), s.index)


def q_growth(monthly):
    q = monthly.groupby(monthly.index.asfreq("Q")).agg(["mean", "count"])
    return (q["mean"][q["count"] == 3].pct_change() * 100).dropna()


def growth(s):
    return (s.pct_change() * 100).dropna()


def fit(y, X, drop_covid=True, upto=None):
    d = X.join(y.rename("y"), how="inner").dropna()
    if drop_covid:
        d = d[[q not in COVID for q in d.index]]
    if upto is not None:
        d = d[d.index < upto]
    b, r2 = ols(d["y"].to_numpy(), d.drop(columns="y").to_numpy())
    return b, r2, d.index


def predict(b, row):
    return float(b[0] + b[1:] @ row.to_numpy())


# ---------- 월간 자료 준비 ----------
def fill_fx(fx_m, fx_d, end):
    """월평균이 아직 없는 달: 일별 환율의 평균, 이후는 최근 5영업일 평균을 유지."""
    out, last5 = fx_m.copy(), fx_d.iloc[-5:].mean()
    bym = fx_d.groupby(fx_d.index.to_period("M")).mean()
    for m in pd.period_range(fx_m.index[-1] + 1, end, freq="M"):
        out[m] = bym.get(m, last5)
    return out


def prepare(raw, end, split, semi_shock=None, use_flash=True):
    """(end까지 채운 월간 자료, 지표별 마지막 실적월)"""
    m = {k: raw[k] for k in ["ip", "svc", "con", "pub", "cpi"]}
    m["expv"] = seasonal_adjust(raw["expv"])
    last = {k: s.index[-1] for k, s in m.items()}
    px = px_split(raw["px_usd"], raw["px_semi"], end, semi_shock) if split else ar_extend(raw["px_usd"], end)
    used = []
    if use_flash:
        m["expv"], used = apply_flash(m["expv"], px, raw.get("flash", []))
    full = {k: ar_extend(s, end) for k, s in m.items()}
    full["flash_used"] = used
    fx = fill_fx(raw["fx_m"], raw["fx_d"], end)
    for usd, krw in [(px, "px_krw"), (ar_extend(raw["pm_usd"], end), "pm_krw")]:
        last[krw] = raw[krw].index[-1]
        full[krw] = to_krw(raw[krw], usd, fx, end)
    full["fx"] = fx
    return full, last


# ---------- 백테스트 ----------
def backtest(raw, full, last, y_real, y_defl):
    """분기 내 실적이 0~3개월일 때를 흉내 내 과거 분기를 다시 추정."""
    names = REAL_X + DEFL_X
    act = {k: full[k][:last[k]] for k in names}
    G = {k: q_growth(act[k]) for k in names}
    XR, XD = (pd.DataFrame({k: G[k] for k in c}).dropna() for c in (REAL_X, DEFL_X))
    rows = []
    for q in y_real.index:
        if q < BACKTEST_FROM or q in COVID or q - 1 in COVID or q not in XR.index:
            continue
        br, *_ = fit(y_real, XR, upto=q)
        has_d = q in y_defl.index and q in XD.index
        bd = fit(y_defl, XD, upto=q)[0] if has_d else None
        h = y_real[:q - 1]
        h = h[[i not in COVID for i in h.index]].to_numpy()
        ab, _ = ols(h[1:], h[:-1, None])
        first, qend = q.asfreq("M", "start"), q.asfreq("M", "end")
        for k in range(4):
            cut = first + (k - 1)
            qg = lambda s: q_growth(s[first - 3:]).get(q)
            g = {n: qg(ar_extend(act[n][:cut], qend)) for n in REAL_X + ["cpi"]}
            fx = raw["fx_m"][:cut]
            fx = pd.concat([fx, pd.Series(fx.iloc[-1], pd.period_range(cut + 1, qend, freq="M"), dtype=float)])
            usd = raw["px_usd"][:cut]
            krw = lambda n, u: qg(to_krw(act[n][:cut], u, fx, qend))
            g["pm_krw"] = krw("pm_krw", ar_extend(raw["pm_usd"][:cut], qend))
            g["px_krw"] = krw("px_krw", ar_extend(usd, qend))
            px2 = krw("px_krw", px_split(usd, raw["px_semi"][:cut], qend))
            dx = pd.Series({n: g[n] for n in DEFL_X})
            rows.append(dict(
                q=q, k=k,
                real=y_real[q] - predict(br, pd.Series({n: g[n] for n in REAL_X})),
                defl_all=y_defl[q] - predict(bd, dx) if has_d else np.nan,
                defl_split=y_defl[q] - predict(bd, dx.where(dx.index != "px_krw", px2)) if has_d else np.nan,
                ar=y_real[q] - (ab[0] + ab[1] * h[-1])))
    e = pd.DataFrame(rows)
    rms = lambda s: float(np.sqrt((s.dropna() ** 2).mean()))
    # 반도체를 나눠 연장한 쪽이 과거에 더 정확했을 때만 채택한다
    est = e[e.k < 3]
    d_all, d_split = rms(est.defl_all), rms(est.defl_split)
    split = d_split < d_all
    e["defl"] = e.defl_split if split else e.defl_all
    recent = e.q >= e.q.max() - 11
    tab = {}
    for k in range(4):
        s = e[e.k == k]
        r = s[recent[s.index]]
        tab[k] = dict(real=rms(s.real), real3y=rms(r.real), defl=rms(s.defl), defl3y=rms(r.defl))
        tab[k]["band"] = BAND_SCALE * max(tab[k]["real"], tab[k]["real3y"])
        tab[k]["band_d"] = BAND_SCALE * max(tab[k]["defl"], tab[k]["defl3y"])
    return dict(split=split, d_all=d_all, d_split=d_split, table=tab, ar1=rms(e[e.k == 0].ar), n=int((e.k == 0).sum()),
                start=str(e.q.min()), end=str(e.q.max()))


# ---------- 본 추정 ----------
def months_known(q, last, names):
    """분기 안에서 실적이 확보된 개월 수(지표 중 가장 늦은 것 기준)."""
    first = q.asfreq("M", "start")
    return int(np.clip(min((last[n] - first).n + 1 for n in names), 0, 3))


def annual(levels, year):
    f = lambda y: sum(levels[pd.Period(f"{y}Q{i}", "Q")] for i in range(1, 5))
    return (f(year) / f(year - 1) - 1) * 100


def extend_levels(s, g):
    s = s.copy()
    for q, v in g.items():
        s[q] = s[q - 1] * (1 + v / 100)
    return s


def run(raw, today):
    real, nom = raw["gdp_real"], raw["gdp_nom"]
    target = real.index[-1] + 1                      # 아직 발표되지 않은 첫 분기
    year = target.year                               # 연간 추정 대상
    end_q = max(pd.Period(f"{year}Q4", "Q"), pd.Period(pd.Timestamp(today), "Q"))
    end_m = end_q.asfreq("M", "end")
    full, last = prepare(raw, end_m, split=False)

    y_real = growth(real)
    both = nom.index.intersection(real.index)
    defl = nom[both] / real[both] * 100
    y_defl = growth(defl)
    bt = backtest(raw, full, last, y_real, y_defl)
    full, last = prepare(raw, end_m, split=bt["split"])
    XR = pd.DataFrame({k: q_growth(full[k]) for k in REAL_X}).dropna()
    XD = pd.DataFrame({k: q_growth(full[k]) for k in DEFL_X}).dropna()
    used = full.pop("flash_used")
    nf, _ = prepare(raw, end_m, split=bt["split"], use_flash=False)
    br, r2r, sample = fit(y_real, XR)
    bd, r2d, _ = fit(y_defl, XD)

    g_real = {q: predict(br, XR.loc[q]) for q in pd.period_range(target, end_q, freq="Q")}
    g_defl = {q: predict(bd, XD.loc[q]) for q in pd.period_range(defl.index[-1] + 1, end_q, freq="Q")}
    L_real, L_defl = extend_levels(real, g_real), extend_levels(defl, g_defl)
    L_nom = L_real * L_defl / 100

    XN = pd.DataFrame({k: q_growth(nf[k]) for k in REAL_X}).dropna()
    flash_effect = g_real[target] - predict(br, XN.loc[target])

    known = {q: months_known(q, last, REAL_X) for q in g_real}
    known_d = {q: months_known(q, last, DEFL_X) for q in g_defl}
    band = {q: bt["table"][known[q]]["band"] for q in g_real}
    band_d = {q: bt["table"][known_d[q]]["band_d"] for q in g_defl}

    def bands(fn):
        """분기별 오차를 fn 결과로 옮겨 제곱합으로 합친다 → (실질, 명목)"""
        def bump(L, g, b, q):
            return extend_levels(L, {**g, q: g[q] + b[q]})
        r0, n0 = fn(L_real), fn(L_nom)
        vr = vn = 0.0
        for q in g_real:
            Lr = bump(real, g_real, band, q)
            vr += (fn(Lr) - r0) ** 2
            vn += (fn(Lr * L_defl / 100) - n0) ** 2
        for q in g_defl:
            vn += (fn(L_real * bump(defl, g_defl, band_d, q) / 100) - n0) ** 2
        return vr ** .5, vn ** .5

    a_r, a_n = annual(L_real, year), annual(L_nom, year)
    b_r, b_n = bands(lambda L: annual(L, year))
    yoy = pd.DataFrame({"real": L_real.pct_change(4), "nom": L_nom.pct_change(4)}).dropna() * 100
    yb = {q: bands(lambda L, q=q: (L[q] / L[q - 4] - 1) * 100) for q in g_real}

    # ---------- 1인당 국민소득(달러) ----------
    gni, pop, fx = raw["gni_pc"], raw["pop"], full["fx"]
    y0 = int(gni.index[-1])
    fxa = lambda y: fx[[m.year == y for m in fx.index]].mean()
    pop_y = pop.get(year, pop.iloc[-1])
    f_pop, f_fx = pop_y / pop[y0], fxa(y0) / fxa(year)

    def gni_usd(L):
        s = lambda y: sum(L[pd.Period(f"{y}Q{i}", "Q")] for i in range(1, 5))
        return gni.iloc[-1] * s(year) / s(y0) / f_pop * f_fx

    gni_e = gni_usd(L_nom)
    gni_info = dict(hist=gni, base=y0, est=gni_e, band=gni_e * b_n / (100 + a_n),
                    nom=(L_nom[[q.year == year for q in L_nom.index]].sum()
                         / L_nom[[q.year == y0 for q in L_nom.index]].sum() - 1) * 100,
                    fx=(f_fx - 1) * 100, pop=(f_pop - 1) * 100, fx_y=fxa(year), fx_0=fxa(y0))

    # ---------- 시나리오 ----------
    def scen(name, dq=0.0, L_d=None):
        L = extend_levels(real, {**g_real, target: g_real[target] + dq})
        N = L * (L_defl if L_d is None else L_d) / 100
        return dict(name=name, qoq=g_real[target] + dq, real=annual(L, year), nom=annual(N, year), gni=gni_usd(N))

    ci = {n: float(br[i + 1]) for i, n in enumerate(REAL_X)}
    x = XR.loc[target]
    tq = f"{target.quarter}분기"
    scens = [scen("모형 추정"),
             scen("오차범위 위쪽", band[target]), scen("오차범위 아래쪽", -band[target]),
             scen(f"{tq} 수출물량이 전 분기와 같다면", -ci["expv"] * x["expv"]),
             scen(f"{tq} 서비스업 생산이 1% 늘면", ci["svc"] * (1 - x["svc"]))]
    if g_defl and raw["px_semi"].index[-1] < end_m:
        def defl_path(shock):
            f, _ = prepare(raw, end_m, True, semi_shock=shock)
            X = pd.DataFrame({k: q_growth(f[k]) for k in DEFL_X}).dropna()
            return {q: predict(bd, X.loc[q]) for q in g_defl}
        d0, d1 = defl_path(None), defl_path(-0.10)   # 가격 충격의 효과만 떼어 더한다
        gs = {q: g_defl[q] + d1[q] - d0[q] for q in g_defl}
        nm = raw["px_semi"].index[-1] + 1
        scens.append(scen(f"반도체 수출가격이 {nm.month}월부터 10% 낮아지면", L_d=extend_levels(defl, gs)))

    contrib = {"const": float(br[0])}
    contrib.update({n: float(br[i + 1] * XR.loc[target, n]) for i, n in enumerate(REAL_X)})
    return dict(
        today=today, year=year, target=target, end_q=end_q,
        annual_real=a_r, annual_nom=a_n, band_real=b_r, band_nom=b_n,
        prev_real=annual(L_real, year - 1), prev_nom=annual(L_nom, year - 1),
        qoq=g_real[target], qband=band[target], known=known[target],
        y_real=y_real, y_defl=y_defl, g_real=g_real, band=band, yoy=yoy, yoy_band=yb,
        contrib=contrib, coef_r=dict(zip(["const"] + REAL_X, map(float, br))), r2r=float(r2r),
        coef_d=dict(zip(["const"] + DEFL_X, map(float, bd))), r2d=float(r2d),
        sample=(str(sample[0]), str(sample[-1])), backtest=bt,
        flash=used, flash_effect=flash_effect, nom_level=L_nom,
        gni=gni_info, scens=scens, late=late_data(raw, today),
        monthly=full, last=last, nom_last=nom.index[-1])


def late_data(raw, today):
    """통상 발표일이 지났는데도 안 들어온 자료 목록 [(이름, 기간)]"""
    out = []
    for k, days in DUE_DAYS.items():
        nxt = raw[k].index[-1] + 1
        if pd.Timestamp(today) > nxt.end_time.normalize() + pd.Timedelta(days=days):
            out.append((k, nxt))
    return out


def saar(g):
    return ((1 + g / 100) ** 4 - 1) * 100
