"""Vector candle and volume panel. Missing buckets occupy their original columns."""
from reportlab.lib import colors
from reportlab.platypus import Flowable


class CandlePanel(Flowable):
    def __init__(self, bars):
        super().__init__()
        self.bars = bars
        self.width = 488
        self.height = 181

    def draw(self):
        c = self.canv
        bars = [b for b in self.bars if b]
        if not bars:
            return
        lo, hi = min(b["l"] for b in bars), max(b["h"] for b in bars)
        span = hi - lo or max(hi * .002, .000001)
        lo, hi = lo - span * .05, hi + span * .05
        vmax = max(b["vol"] for b in bars) or 1
        left, right = 2, self.width - 54
        step = (right - left) / len(self.bars)
        y = lambda price: 48 + 120 * (price - lo) / (hi - lo)
        c.setFont("Helvetica", 8)
        for i in range(4):
            value = lo + (hi - lo) * i / 3
            c.setStrokeColor(colors.HexColor("#D7E2DE"))
            c.line(left, y(value), right, y(value))
            c.setFillColor(colors.HexColor("#475F65"))
            c.drawString(right + 5, y(value) - 3, f"{value:,.7g}")
        for i, bar in enumerate(self.bars):
            if not bar:
                continue
            x = left + (i + .5) * step
            ink = colors.HexColor("#187967" if bar["c"] >= bar["o"] else "#AB513C")
            c.setFillColor(ink)
            c.setStrokeColor(ink)
            c.line(x, y(bar["l"]), x, y(bar["h"]))
            c.rect(x - step * .31, y(min(bar["o"], bar["c"])), step * .62,
                   max(.85, abs(y(bar["c"]) - y(bar["o"]))), stroke=0, fill=1)
            c.rect(x - step * .31, 18, step * .62, 23 * bar["vol"] / vmax, stroke=0, fill=1)
            if i in (0, 9, 18, 27, len(self.bars)-1):
                c.setFillColor(colors.HexColor("#475F65"))
                c.drawString(max(0, x - 10), 5, bar["time"][-5:])
        c.setFillColor(colors.HexColor("#475F65"))
        c.drawString(right + 5, 23, f"{vmax:.3g} max")
