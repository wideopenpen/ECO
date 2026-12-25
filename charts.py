"""외부 라이브러리 없이 SVG 문자열을 만드는 작은 차트 도구."""
from html import escape

import numpy as np


def ticks(lo, hi, n=5):
    raw = (hi - lo) / n
    mag = 10 ** np.floor(np.log10(raw))
    step = min((s * mag for s in (1, 2, 2.5, 5, 10)), key=lambda s: abs(s - raw))
    a, b = np.floor(lo / step) * step, np.ceil(hi / step) * step
    return [round(float(v), 6) for v in np.arange(a, b + step / 2, step)]


def fnum(v):
    return f"{v:g}".replace("-", "−")


def signed(v, d=1):
    s = f"{v:+.{d}f}"
    if float(s) == 0:
        return s[1:]
    return s.replace("-", "−")


class Plot:
    def __init__(self, w, h, lo, hi, n, label, pad=(14, 12, 28, 40), grid=5):
        self.w, self.h, self.n = w, h, n
        self.t, self.r, self.b, self.l = pad
        tk = ticks(lo, hi, grid)
        self.lo, self.hi = tk[0], tk[-1]
        self.o = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{escape(label)}">']
        for v in tk:
            y = self.y(v)
            c = "zero" if v == 0 else "grid"
            self.o.append(f'<line class="{c}" x1="{self.l}" x2="{w - self.r}" y1="{y:.1f}" y2="{y:.1f}"/>'
                          f'<text class="ax" x="{self.l - 7}" y="{y + 4:.1f}" text-anchor="end">{fnum(v)}</text>')

    def y(self, v):
        return self.t + (self.hi - v) / (self.hi - self.lo) * (self.h - self.t - self.b)

    @property
    def slot(self):
        return (self.w - self.l - self.r) / self.n

    def x(self, i):
        return self.l + (i + .5) * self.slot

    def xlab(self, i, s):
        self.o.append(f'<text class="ax" x="{self.x(i):.1f}" y="{self.h - 8}" text-anchor="middle">{escape(s)}</text>')

    def line(self, pts, cls):
        d = " ".join(f"{self.x(i):.1f},{self.y(v):.1f}" for i, v in pts)
        self.o.append(f'<polyline class="ln {cls}" points="{d}"/>')

    def area(self, pts, cls):
        d = [f"{self.x(i):.1f},{self.y(b):.1f}" for i, a, b in pts]
        d += [f"{self.x(i):.1f},{self.y(a):.1f}" for i, a, b in reversed(pts)]
        self.o.append(f'<polygon class="band {cls}" points="{" ".join(d)}"/>')

    def dot(self, i, v, cls, r=4):
        self.o.append(f'<circle class="dot {cls}" cx="{self.x(i):.1f}" cy="{self.y(v):.1f}" r="{r}"/>')

    def bar(self, i, v, cls, width=None):
        w = min(width or 26, self.slot * .7)
        x, y0, y1 = self.x(i) - w / 2, self.y(0), self.y(v)
        r = min(3, abs(y1 - y0), w / 2)
        s = 1 if v >= 0 else -1
        self.o.append(f'<path class="bar {cls}" d="M{x:.1f},{y0:.1f}V{y1 + s * r:.1f}Q{x:.1f},{y1:.1f} {x + r:.1f},{y1:.1f}'
                      f'H{x + w - r:.1f}Q{x + w:.1f},{y1:.1f} {x + w:.1f},{y1 + s * r:.1f}V{y0:.1f}Z"/>')

    def err(self, i, a, b):
        x = self.x(i)
        ya, yb = self.y(a), self.y(b)
        self.o.append(f'<path class="err" d="M{x:.1f},{ya:.1f}V{yb:.1f}M{x - 5:.1f},{ya:.1f}h10M{x - 5:.1f},{yb:.1f}h10"/>')

    def text(self, i, v, s, dy=-8, anchor="middle", cls="val", dx=0):
        self.o.append(f'<text class="{cls}" x="{self.x(i) + dx:.1f}" y="{self.y(v) + dy:.1f}" text-anchor="{anchor}">{escape(s)}</text>')

    def hits(self, tips):
        """칸마다 투명한 감지 영역 → 마우스·터치·키보드로 값 확인"""
        for i, t in enumerate(tips):
            if t:
                self.o.append(f'<rect class="hit" x="{self.l + i * self.slot:.1f}" y="{self.t}" width="{self.slot:.1f}" '
                              f'height="{self.h - self.t - self.b}" data-t="{escape(t)}"/>')

    def svg(self):
        return "".join(self.o) + "</svg>"
