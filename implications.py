"""사회적 의미와 함의 페이지(implications.html). 숫자와 문장 모두 갱신할 때마다 새로 만든다."""
import math
import re
from html import escape

import extras as X
from charts import signed

EXPEND = [("민간소비", "e_pc"), ("정부소비", "e_gc"), ("건설투자", "e_ci"), ("설비투자", "e_fi"),
          ("지식재산투자", "e_ip"), ("순수출", "e_nx")]


def pct(v, d=1):
    return f"{v:.{d}f}".replace("-", "−")


def moved(v, d=1):
    """3.0% 늘었습니다 / 줄었습니다"""
    return f"{abs(v):.{d}f}% {'늘었습니다' if v >= 0 else '줄었습니다'}"


# ---------- 계산 ----------
def facts(raw, r):
    f = dict(year=r["year"], real=r["annual_real"], nom=r["annual_nom"], gni=r["gni"]["est"],
             gni0=r["gni"]["hist"].iloc[-1], base=r["gni"]["base"], date=r["today"])
    if X.has(raw, "i_w", "i_s", "i_t", "i_y"):
        y, q = raw["i_y"], raw["i_y"].index[-1]
        c = {k: (raw[k][q] - raw[k][q - 4]) / y[q - 4] * 100 for k in ("i_w", "i_s", "i_t")}
        g = lambda k: (raw[k][q] / raw[k][q - 4] - 1) * 100
        f["inc"] = dict(q=X.qn(q), w=c["i_w"], s=c["i_s"], t=c["i_t"], gw=g("i_w"), gs=g("i_s"), gy=g("i_y"))
        e = X.labor_share_est(raw, r)
        if e is not None:
            f["ls"] = (float(raw["ls"][r["year"] - 1]), e)
    if X.has(raw, "semi_vol", "px_semi"):
        v, p = ((raw[k].pct_change(12) * 100).dropna() for k in ("semi_vol", "px_semi"))
        m = v.index.intersection(p.index)[-1]
        f["semi"] = dict(m=f"{m.year}년 {m.month}월", vol=v[m], px=p[m])
    b = r["scens"][0]
    s = next((x for x in r["scens"][1:] if "반도체" in x["name"]), None)
    if s:
        f["drop"] = dict(name=s["name"], nom=s["nom"] - b["nom"], real=s["real"] - b["real"], gni=s["gni"] - b["gni"])
    if X.has(raw, "e_gdp", *[k for _, k in EXPEND]):
        idx = raw["e_gdp"].index[-4:]
        f["exp"] = dict(a=X.qn(idx[0]), b=X.qn(idx[-1]), gdp=float(raw["e_gdp"][idx].sum()),
                        rows=[(n, float(raw[k][idx].sum())) for n, k in EXPEND])
    return f


# ---------- 그림 ----------
def split(parts, label):
    """전체를 100으로 본 띠. parts: (이름, 비중, 색)"""
    seg = "".join(f'<i class="{c}" style="flex:{v:.2f}">{f"<b>{v:.0f}</b>" if v >= 6 else ""}</i>' for _, v, c in parts)
    key = "".join(f'<span><i class="{c}"></i>{n} {v:.0f}</span>' for n, v, c in parts)
    return f'<div class="split" role="img" aria-label="{escape(label)}">{seg}</div><div class="key sk">{key}</div>'


def whole(vals):
    """합이 100이 되게 반올림한다."""
    k = 100 / sum(vals)
    v = [x * k for x in vals]
    o = [math.floor(x) for x in v]
    for i in sorted(range(len(v)), key=lambda i: o[i] - v[i])[:100 - sum(o)]:
        o[i] += 1
    return o


def bars(rows, unit=""):
    """(이름, 값, 색). 음수가 있으면 가운데 0선을 둔다."""
    hi, lo = max([v for _, v, _ in rows] + [0]), min([v for _, v, _ in rows] + [0])
    w = (hi - lo) or 1
    z = -lo / w * 100
    o = ""
    for n, v, c in rows:
        left = z if v >= 0 else z - abs(v) / w * 100
        o += (f'<div class="br"><span>{escape(n)}</span><i><b class="{c}" style="left:{left:.1f}%;width:{abs(v) / w * 100:.1f}%"></b>'
              f'<u style="left:{z:.1f}%"></u></i><em>{signed(v)}{unit}</em></div>')
    return o


# ---------- 문단 ----------
def sec_price(f):
    y, real, nom = f["year"], f["real"], f["nom"]
    sub = '경제 규모가 늘어난 이유'
    if real > 0 and nom - real >= .2:
        a = math.log1p(real / 100) / math.log1p(nom / 100) * 100
        a, b = whole([a, 100 - a])
        head = "더 만든 것보다 값이 오른 몫이 크다" if b > 50 else "값보다 생산이 성장을 이끌었다"
        body = (f"<p>{y}년 명목성장률은 {pct(nom)}%, 실질성장률은 {pct(real)}%로 추정됩니다. 늘어난 경제 규모를 100으로 보면 "
                f"더 많이 생산한 몫이 {a}, 값이 오른 몫이 {b}입니다.</p>")
        fig = split([("더 많이 생산한 몫", a, "a"), ("값이 오른 몫", b, "b")], f"생산 {a}, 가격 {b}")
        mean = ("값이 오른 덕에 커진 경제는 값이 내리면 줄어들 수 있습니다. 늘어난 세금 수입이나 기업 이익을 해마다 들어올 돈으로 보면 "
                "나중에 재정과 투자 계획이 흔들릴 수 있습니다." if b > 50 else
                "생산이 이끈 성장은 일자리로 이어질 여지가 상대적으로 큽니다. 어느 산업에서 늘었는지를 함께 봐야 합니다.")
    else:
        sub = "실질성장률과 명목성장률"
        d = nom - real
        head = "물가가 성장률을 깎아 내렸다" if d <= -.2 else "생산은 줄고 값은 올랐다" if d >= .2 else "실질과 명목이 비슷하게 움직였다"
        body = f"<p>{y}년 실질성장률은 {pct(real)}%, 명목성장률은 {pct(nom)}%로 추정됩니다.</p>"
        fig = bars([("실질", real, "a"), ("명목", nom, "b")], "%")
        mean = ("명목이 실질보다 낮으면 경제 전체의 물가가 내렸다는 뜻입니다. 빚의 실제 부담이 커지고 세금 수입이 기대에 못 미칠 수 있습니다." if d <= -.2 else
                "생산이 줄어드는데 값이 오르면 가계는 일자리와 물가의 부담을 함께 집니다." if d >= .2 else
                "경제 전체의 물가가 거의 움직이지 않았다는 뜻입니다. 성장률을 그대로 생산의 변화로 읽어도 큰 차이가 없습니다.")
    return f"<section><h2>{head}</h2>{body}<h3>{sub}</h3>{fig}<p class='mean'>{mean}</p></section>"


def sec_income(f):
    i = f.get("inc")
    if not i:
        return ""
    o = f'<p>{i["q"]} 명목 GDP는 1년 전보다 {moved(i["gy"])}. '
    fig = ""
    if min(i["w"], i["s"], i["t"]) > 0:
        w, s, t = whole([i["w"], i["s"], i["t"]])
        o += f"늘어난 소득이 100원이라면 임금 등 피용자보수로 {w}원, 기업과 자영업의 영업잉여로 {s}원이 갔습니다.</p>"
        fig = ("<h3>늘어난 소득 100원의 행방</h3>"
               + split([("임금", w, "a"), ("기업·자영업", s, "b"), ("생산·수입세", t, "n")], f"임금 {w}원, 기업과 자영업 {s}원, 세금 {t}원"))
    else:
        o += f'피용자보수는 {moved(i["gw"])}. 영업잉여는 {moved(i["gs"])}.</p>'
    fig += '<h3>1년 사이 변화율</h3>' + bars([("임금", i["gw"], "a"), ("영업잉여", i["gs"], "b")], "%")
    more, near = i["gs"] > i["gw"], abs(i["gs"] - i["gw"]) < .5
    if "ls" in f:
        a, b = f["ls"]
        y = f["year"]
        d = b - a
        wd = "줄어들" if d < 0 else "늘어날"
        fig += (f'<h3>국민소득 100원 중 노동의 몫</h3><p class="sub">{y}년은 추정</p>'
                + "".join(f'<div class="dots"><span>{k}년<b>{pct(v)}원</b></span><div role="img" aria-label="100칸 중 {round(v)}칸">'
                          + "".join(f'<i{" class=on" if n < round(v) else ""}></i>' for n in range(100)) + "</div></div>"
                          for k, v in ((y - 1, a), (y, b)))
                + f'<p>노동의 몫은 {abs(d):.1f}%포인트 {wd} 것으로 추정됩니다.</p>')
    mean = ("성장률이 높아도 월급이 그만큼 오르지 않으면 많은 가계는 성장을 체감하기 어렵습니다. 이익이 임금, 투자, 배당 가운데 어디로 흘러가는지가 다음 질문입니다."
            if more else "임금이 이익보다 나은 흐름을 보였습니다. 가계의 소비 여력에는 도움이 되지만, 이익이 부진한 기업에서 고용이 유지되는지 지켜봐야 합니다.")
    if near:
        mean = "임금과 이익이 비슷한 속도로 움직였습니다. 성장의 몫이 한쪽으로 쏠리지 않았지만, 업종과 기업 규모에 따른 차이는 따로 살펴야 합니다."
    head = "임금과 이익이 비슷하게 움직였다" if near else "이익이 임금보다 빨리 늘었다" if more and i["gs"] > 0 else "임금이 이익보다 더 부진했다" if more else "임금이 이익보다 나은 흐름을 보였다"
    return f"<section class='soft'><h2>{head}</h2>{o}{fig}<p class='mean'>{mean}</p></section>"


def sec_demand(f):
    e = f.get("exp")
    if not e:
        return ""
    c = dict(e["rows"])["민간소비"]
    o = (f'<p>{e["a"]}부터 {e["b"]}까지 네 분기의 전기비 성장률을 더하면 {signed(e["gdp"])}%p입니다. '
         f'이 가운데 민간소비가 보탠 몫은 {signed(c)}%p입니다.</p>')
    fig = "<h3>네 분기 성장에 보탠 몫, %p</h3>" + bars([(n, v, "a" if n == "민간소비" else "n") for n, v in e["rows"]])
    low = e["gdp"] > 0 and c < e["gdp"] / 3
    head = "가계의 지갑은 성장만큼 열리지 않았다" if low else "가계 소비가 성장에 얼마나 보탰나"
    mean = ("동네 상점과 음식점의 매출은 수출이 아니라 가계 소비에 달려 있습니다. 성장률이 높은데도 자영업이 어렵다는 말이 함께 나올 수 있는 이유입니다."
            if low else "소비가 함께 늘어난 성장은 내수 업종과 자영업까지 퍼질 가능성이 상대적으로 큽니다.")
    return (f"<section><h2>{head}</h2>{o}{fig}<p class='sub'>한국은행 발표치. 재고와 통계 오차는 뺐습니다. 분기 전기비 기여도의 단순 합계입니다.</p>"
            f"<p class='mean'>{mean}</p></section>")


def sec_semi(f):
    s, d = f.get("semi"), f.get("drop")
    if not s:
        return ""
    o = f'<p>{s["m"]} 반도체 수출은 1년 전보다 물량이 {moved(s["vol"], 0)}. 달러 단가는 {abs(s["px"]):.0f}% {"올랐습니다" if s["px"] >= 0 else "내렸습니다"}.</p>'
    fig = "<h3>반도체 수출, 1년 전 대비</h3>" + bars([("물량", s["vol"], "a"), ("단가", s["px"], "b")], "%")
    if d:
        m = re.search(r"\d+월", d["name"])
        fig += (f'<h3>반도체 값이 {m.group(0) + "부터 " if m else ""}10% 내린다면</h3><div class="hit3"><div><b>{signed(d["real"], 2)}%p</b>실질성장률</div>'
                f'<div><b>{signed(d["nom"], 2)}%p</b>명목성장률</div><div><b>{f"{d["gni"]:+,.0f}".replace("-", "−")}달러</b>1인당 국민소득</div></div>'
                f'<p class="sub">{f["year"]}년 연간 수치의 변화. 값이 내린 달만 반영한 단순 계산이라, 이듬해까지 이어지면 영향은 더 커집니다.</p>')
    up = s["px"] > s["vol"] and s["px"] > 0
    head = "한 품목의 값에 나라 살림이 흔들린다" if up else "반도체는 값과 물량을 나눠 봐야 한다"
    mean = ("수출이 잘되는 동안에는 국민소득과 세금 수입이 함께 늘어 위험이 잘 보이지 않습니다. 공장이 있는 지역과 관련 업종은 값이 꺾일 때 먼저 영향을 받을 수 있습니다."
            if up else
            "값이 내리면 같은 양을 팔아도 수출액과 기업 이익이 줄어듭니다. 세금 수입과 공장 지역의 경기까지 이어지는지 살펴야 합니다." if s["px"] < 0 else
            "값보다 물량이 늘어나는 시기에는 공장 가동과 고용에 미치는 영향이 상대적으로 큽니다.")
    return f"<section class='soft'><h2>{head}</h2>{o}{fig}<p class='mean'>{mean}</p></section>"


def sec_who(f):
    price = f["real"] > 0 and f["nom"] > 2 * f["real"]
    i = f.get("inc")
    rows = [("정부", "값이 올라 늘어난 세금 수입은 다시 줄어들 수 있습니다." if price else "명목성장률은 세금 수입을 가늠하는 기준입니다.",
             "늘어난 세금 수입을 해마다 나갈 지출에 묶기 전에, 한 해에 그칠 몫을 따로 계산합니다." if price
             else "세입 예산을 짤 때 실질성장률뿐 아니라 물가 전망도 함께 점검합니다."),
            ("기업", "이익이 임금보다 빨리 늘었습니다." if i and i["gs"] > max(i["gw"], 0) + .5 else "임금과 이익의 흐름을 함께 봐야 합니다.",
             "이익을 협력업체 단가, 임금, 투자에 어떻게 나눴는지 공개합니다."),
            ("가계", "평균 소득의 증가가 내 소득의 증가를 뜻하지는 않습니다.",
             "1인당 국민소득보다 내 임금과 물가를 비교해 살림 계획을 세웁니다."),
            ("언론", "실질과 명목 가운데 무엇을 쓰느냐에 따라 전혀 다른 기사가 됩니다.",
             "두 숫자를 함께 쓰고, 누구의 소득이 늘었는지를 이어서 확인합니다.")]
    b = "".join(f"<div><h3>{a}</h3><p>{x}</p><p>{y}</p></div>" for a, x, y in rows)
    return f"<section><h2>그래서 누가 무엇을 봐야 하나</h2><div class='act'><div class='ah'><span>주체</span><span>결과가 뜻하는 것</span><span>할 수 있는 일</span></div>{b}</div></section>"


CARE = """<section class="soft"><h2>함의를 말할 때 조심할 점</h2><div class="care">
<div><h3>1인당 국민소득은 가계의 돈이 아니다</h3><p>기업과 정부가 번 몫까지 더해 인구로 나눈 값입니다. 가족 수를 곱해 가구 소득처럼 쓰면 틀립니다.</p></div>
<div><h3>영업잉여가 모두 대기업 이익은 아니다</h3><p>자영업자의 소득도 들어 있습니다. 대기업과 자영업의 사정은 이 자료만으로 나눠 볼 수 없습니다.</p></div>
<div><h3>올해 숫자는 아직 추정이다</h3><p>연간 성장률, 국민소득, 노동의 몫은 비공식 추정치입니다. 한국은행 발표가 나오면 달라질 수 있습니다.</p></div>
</div></section>"""

CSS = """
.hd{background:var(--soft)}.hd .wrap{padding-top:26px;padding-bottom:34px}.hd h1{font-size:36px;line-height:1.3;margin:14px 0 10px;text-wrap:balance}.hd p{margin:0}
a{color:inherit;text-underline-offset:3px}
main section{padding:38px 0}.soft{background:var(--soft);box-shadow:0 0 0 100vmax var(--soft);clip-path:inset(0 -100vmax)}
section h2{font-size:25px;margin-bottom:8px;text-wrap:balance}section p{margin:0 0 10px}h3{margin-top:24px}
.mean{border-top:2px solid var(--ink);padding-top:12px;margin-top:26px!important;font-size:17px}
.split{display:flex;gap:2px;height:76px;margin-top:8px}.split i{display:flex;align-items:center;justify-content:center;font-style:normal;color:#fff;font-size:24px;min-width:0}
.split .a,.key .a,.br .a{background:var(--a)}.split .b,.key .b,.br .b{background:var(--b)}.split .n,.key .n,.br .n{background:var(--mut)}.sk{font-size:15px;color:var(--ink)}
@media (prefers-color-scheme:dark){.split i{color:#0c1716}}
.br{display:grid;grid-template-columns:104px 1fr 72px;gap:12px;align-items:center;padding:6px 0;font-size:15px}.br i{position:relative;height:22px}.br b{position:absolute;top:0;bottom:0;border-radius:2px}
.br u{position:absolute;top:-6px;bottom:-6px;width:1px;background:var(--mut)}.br em{font-style:normal;font-weight:700;text-align:right}
.dots{display:grid;grid-template-columns:104px 1fr;gap:12px;align-items:center;margin:12px 0}.dots span{font-size:15px}.dots span b{display:block;font-size:24px;line-height:1.25}
.dots div{display:grid;grid-template-columns:repeat(25,1fr);gap:4px;max-width:560px}.dots i{aspect-ratio:1;border-radius:50%;background:var(--mut);opacity:.25}.dots .on{background:var(--a);opacity:1}
.hit3{display:grid;grid-template-columns:repeat(3,1fr);gap:20px;margin:10px 0}.hit3 div{font-size:15px}.hit3 b{display:block;font-size:26px;line-height:1.3}
.act{border-top:2px solid var(--ink);margin-top:16px}.act>div{display:grid;grid-template-columns:72px 1fr 1.15fr;gap:6px 26px;padding:15px 0;border-bottom:1px solid var(--line)}.act h3,.act p{margin:0}.act .ah{padding:8px 0;color:var(--mut)}.ah span{font-size:14px}
.care{display:grid;grid-template-columns:repeat(3,1fr);gap:26px}.care h3{margin-top:12px}footer{margin-top:0}
@media (max-width:640px){.hd h1{font-size:28px}.act>div,.care{grid-template-columns:1fr}.care{gap:4px}.act .ah{display:none}.dots,.br{grid-template-columns:76px 1fr}.br{grid-template-columns:76px 1fr 64px}.hit3{gap:10px}.hit3 b{font-size:20px}}
"""


def page(f, title, css, demo=False):
    d = f["date"]
    lead = (f'{f["year"]}년 실질성장률 {pct(f["real"])}%, 명목성장률 {pct(f["nom"])}%, 1인당 국민소득 {f["gni"]:,.0f}달러(추정). '
            "이 숫자가 가계와 기업, 나라 살림에 뜻하는 것을 그림으로 풀었습니다.")
    body = sec_price(f) + sec_income(f) + sec_demand(f) + sec_semi(f) + sec_who(f) + CARE
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}, 사회적 의미와 함의</title><meta name="description" content="{escape(lead)}">
{css}<style>{CSS}</style></head><body>
<div class="hd"><div class="wrap"><p class="sub"><a href="./">{escape(title)}</a> · {d.year}년 {d.month}월 {d.day}일 갱신</p>
{'<p class="demo">화면 확인용 가상 자료입니다. 아래 숫자는 실제 경제와 무관합니다.</p>' if demo else ''}
<h1>성장률 뒤에서 누구의 살림이 나아졌나</h1><p>{lead}</p></div></div>
<main class="wrap">{body}</main>
<footer class="wrap"><p><a href="./"><b>성장률 추정으로 돌아가기</b></a></p>
<p>숫자는 한국은행 경제통계시스템(ECOS) 자료와 이 사이트의 추정에서 가져왔고, 자료가 갱신되면 문장도 함께 바뀝니다. 사회적 의미와 할 수 있는 일은 자료에 대한 해석이며 한국은행이나 정부의 의견이 아닙니다.</p>
<p>생산과 가격의 몫은 실질·명목성장률의 로그 비율로 나눴습니다. 노동의 몫은 피용자보수를 피용자보수와 순영업잉여의 합으로 나눈 값입니다.</p></footer>
</body></html>"""


def render(raw, r, title, template, demo=False):
    css = re.search(r"<style>.*?</style>", template, re.S).group(0)
    return page(facts(raw, r), title, css, demo)


FALLBACK = ('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>사회적 의미와 함의</title><body style="font:16px/1.7 sans-serif;max-width:640px;margin:60px auto;padding:0 20px">'
            '<p>이번 갱신에서 이 페이지를 만들지 못했습니다. 다음 갱신 때 다시 시도합니다.</p><p><a href="./">성장률 추정으로 돌아가기</a></p></body></html>')
