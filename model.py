"""월간 지표 → 분기 GDP 브리지 모형.

실질 전기비 = 상수 + Σ 계수 × 지표의 분기 증가율
디플레이터 전기비 = 상수 + Σ 계수 × 물가의 분기 증가율
명목 = 실질 × 디플레이터
"""
import holidays
import numpy as np
import pandas as pd
from statsmodels.tsa.seasonal import STL

from config import DEFL_X, REAL_X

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


def prepare(raw, end):
    """(end까지 채운 월간 자료, 지표별 마지막 실적월)"""
    m = {k: raw[k] for k in ["ip", "svc", "con", "pub", "cpi"]}
    m["expv"] = seasonal_adjust(raw["expv"])
    last = {k: s.index[-1] for k, s in m.items()}
    full = {k: ar_extend(s, end) for k, s in m.items()}
    fx = fill_fx(raw["fx_m"], raw["fx_d"], end)
    for usd, krw in [("px_usd", "px_krw"), ("pm_usd", "pm_krw")]:
        last[krw] = raw[krw].index[-1]
        u, k = ar_extend(raw[usd], end), raw[krw].copy()
        base = k.index[-1]
        for mth in pd.period_range(base + 1, end, freq="M"):
            k[mth] = k[base] * (u[mth] / u[base]) * (fx[mth] / fx[base])
        full[krw] = k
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
            g = {n: q_growth(ar_extend(act[n][:cut], qend)[q.asfreq("M", "start") - 3:]).get(q)
                 for n in names}
            rows.append(dict(
                q=q, k=k,
                real=y_real[q] - predict(br, pd.Series({n: g[n] for n in REAL_X})),
                defl=y_defl[q] - predict(bd, pd.Series({n: g[n] for n in DEFL_X})) if has_d else np.nan,
                ar=y_real[q] - (ab[0] + ab[1] * h[-1])))
    e = pd.DataFrame(rows)
    rms = lambda s: float(np.sqrt((s.dropna() ** 2).mean()))
    recent = e.q >= e.q.max() - 11
    tab = {}
    for k in range(4):
        s = e[e.k == k]
        r = s[recent[s.index]]
        tab[k] = dict(real=rms(s.real), real3y=rms(r.real), defl=rms(s.defl), defl3y=rms(r.defl))
        tab[k]["band"] = BAND_SCALE * max(tab[k]["real"], tab[k]["real3y"])
        tab[k]["band_d"] = BAND_SCALE * max(tab[k]["defl"], tab[k]["defl3y"])
    return dict(table=tab, ar1=rms(e[e.k == 0].ar), n=int((e.k == 0).sum()),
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
    full, last = prepare(raw, end_q.asfreq("M", "end"))

    y_real = growth(real)
    both = nom.index.intersection(real.index)
    defl = nom[both] / real[both] * 100
    y_defl = growth(defl)
    XR = pd.DataFrame({k: q_growth(full[k]) for k in REAL_X}).dropna()
    XD = pd.DataFrame({k: q_growth(full[k]) for k in DEFL_X}).dropna()
    br, r2r, sample = fit(y_real, XR)
    bd, r2d, _ = fit(y_defl, XD)
    bt = backtest(raw, full, last, y_real, y_defl)

    g_real = {q: predict(br, XR.loc[q]) for q in pd.period_range(target, end_q, freq="Q")}
    g_defl = {q: predict(bd, XD.loc[q]) for q in pd.period_range(defl.index[-1] + 1, end_q, freq="Q")}
    L_real, L_defl = extend_levels(real, g_real), extend_levels(defl, g_defl)
    L_nom = L_real * L_defl / 100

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
        monthly=full, last=last, nom_last=nom.index[-1])


def saar(g):
    return ((1 + g / 100) ** 4 - 1) * 100
