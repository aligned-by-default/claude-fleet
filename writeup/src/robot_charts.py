"""Static SVG versions of the two robot charts in the 'Claude Goals' Claude Doc (rev 296),
same data, formulas and layout as the doc's components; colours use the page's CSS tokens."""
import math, datetime as dt

INK, QUIET, MUTED, ACCENT, GRID, AXIS, REF = "var(--ink)", "var(--dim)", "var(--faint)", "var(--c1)", "var(--line)", "var(--dim)", "var(--faint)"
esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
def day(d): return dt.date.fromisoformat(d).toordinal()

def chart_trends():
    epoch = [("FrontierMath", .531, True), ("AIME", .471, True), ("GPQA Diamond", .470, True), ("Mystery puzzles", .440, True),
             ("Chess puzzles", .430, True), ("SWE-bench Verified", .275, False)]
    robots = [("GPT-6 Astra", "2026-09-03", 31.5, 69.4, True), ("GPT-6.2 Astra", "2026-11-17", 23.6, 79, True), ("GPT-6.3 Astra", "2026-12-11", 22.2, 96, True),
              ("Claude Fable 5.1", "2026-09-01", 31.7, 46.3, False), ("Claude Opus 5.5", "2026-09-22", 30.1, 48.8, False), ("GPT-6.1 Sol", "2026-09-29", 29.3, 64.6, False),
              ("Gemini 4 Argon", "2026-09-30", 48.5, 55.3, False), ("Gemini 4 Carbon", "2026-10-28", 56.7, 43, False), ("Claude Fable 5.2", "2026-11-09", 40.6, 74.6, False),
              ("Gemini 4 Hydrogen", "2026-11-12", 52.2, 58.4, False), ("GPT-6.2 Sol", "2026-11-17", 16.9, 78.1, False)]
    yr = lambda q: (1 / (1 - q)) ** 4
    prim = [e for e in epoch if e[2]]
    avg = math.exp(sum(math.log(yr(e[1])) for e in prim) / len(prim))
    fr = [r for r in robots if r[4]]
    n = len(fr); mx = sum(day(r[1]) for r in fr) / n; my = sum(math.log(r[2]) for r in fr) / n
    b = sum((day(r[1]) - mx) * (math.log(r[2]) - my) for r in fr) / sum((day(r[1]) - mx) ** 2 for r in fr); a = my - b * mx
    speed = math.exp(-b * 365.25)
    first, last = fr[0], fr[-1]
    fail = (100 - first[3]) / (100 - last[3]); months = round((day(last[1]) - day(first[1])) / 30.44)
    pT, pB, W = 120, 260, 210; ox1, ox2, ox3 = 24, 274, 524
    X1 = lambda v: ox1 + 92 + math.log10(v) / math.log10(25) * (W - 100)
    dA, dB = day("2026-08-25"), day("2026-12-20")
    XT = lambda ox, d: ox + 30 + (d - dA) / (dB - dA) * (W - 40)
    Y2 = lambda v: pB - (math.log10(v) - 1) / (math.log10(60) - 1) * (pB - pT)
    Y3 = lambda v: pB - (v - 40) / 60 * (pB - pT)
    dot = lambda r: INK if r[4] else (ACCENT if r[0].startswith("Claude") else MUTED)
    mons = [("2026-09-01", "Sep"), ("2026-10-01", "Oct"), ("2026-11-01", "Nov"), ("2026-12-01", "Dec")]
    o = [f'<svg viewBox="0 0 760 300" role="img" aria-label="Inference gets cheaper, robot tasks get faster, and success rises" font-size="11">',
         f'<text x="24" y="26" font-size="16" font-weight="600" fill="{INK}">Robots get cheaper, faster and more reliable at the same time</text>',
         f'<text x="24" y="46" font-size="12" fill="{QUIET}">Measured rates only, no extrapolation. Dark dots: top OpenAI Astra models; blue: Claude; grey: others.</text>',
         f'<text x="{ox1}" y="76" font-size="13" font-weight="600" fill="{INK}">1. Inference: {yr(epoch[-1][1]):.0f}× cheaper/yr</text>',
         f'<text x="{ox1}" y="94" font-size="10.5" fill="{QUIET}">Agentic rate (blue, SWE-bench), used in chart 4</text>']
    for i, (bench, q, p) in enumerate(epoch):
        y = pT + 2 + i * 22
        o += [f'<text x="{ox1 + 86}" y="{pT + 6 + i * 22}" text-anchor="end" font-size="10.5" fill="{QUIET if p else INK}">{esc(bench)}</text>',
              f'<line x1="{X1(1):.1f}" x2="{X1(yr(q)):.1f}" y1="{y}" y2="{y}" stroke="{MUTED if p else ACCENT}" stroke-width="6"><title>{esc(bench)}: {yr(q):.1f}× a year</title></line>',
              f'<text x="{X1(yr(q)) + 4:.1f}" y="{pT + 6 + i * 22}" font-size="10.5" fill="{INK}">{yr(q):.0f}×</text>']
    o += [f'<text x="{ox2}" y="76" font-size="13" font-weight="600" fill="{INK}">2. Time per task: {speed:.1f}× faster/yr</text>',
          f'<text x="{ox2}" y="94" font-size="10.5" fill="{QUIET}">Minutes per task, log scale (AA-Robotics)</text>']
    for v in (10, 20, 40):
        o += [f'<line x1="{ox2 + 30}" x2="{ox2 + W - 10}" y1="{Y2(v):.1f}" y2="{Y2(v):.1f}" stroke="{GRID}"/>',
              f'<text x="{ox2 + 26}" y="{Y2(v) + 4:.1f}" text-anchor="end" font-size="10.5" fill="{QUIET}">{v}</text>']
    for d, lab in mons:
        o.append(f'<text x="{XT(ox2, day(d)):.1f}" y="{pB + 16}" text-anchor="middle" font-size="10.5" fill="{QUIET}">{lab}</text>')
    o.append(f'<line x1="{XT(ox2, day(first[1])):.1f}" x2="{XT(ox2, day(last[1])):.1f}" y1="{Y2(math.exp(a + b * day(first[1]))):.1f}" y2="{Y2(math.exp(a + b * day(last[1]))):.1f}" stroke="{INK}" stroke-width="1.5" stroke-dasharray="4 3"/>')
    for r in robots:
        o.append(f'<circle cx="{XT(ox2, day(r[1])):.1f}" cy="{Y2(r[2]):.1f}" r="{4 if r[4] else 3}" fill="{dot(r)}"><title>{esc(r[0])} ({r[1]}): {r[2]} min</title></circle>')
    o += [f'<text x="{ox3}" y="76" font-size="13" font-weight="600" fill="{INK}">3. Success: {round(first[3])}% → {round(last[3])}% in {months} mo</text>',
          f'<text x="{ox3}" y="94" font-size="10.5" fill="{QUIET}">Intelligence no longer the bottleneck</text>']
    for v in (40, 60, 80, 100):
        if v != 100:
            o.append(f'<line x1="{ox3 + 30}" x2="{ox3 + W - 10}" y1="{Y3(v):.1f}" y2="{Y3(v):.1f}" stroke="{GRID}"/>')
        o.append(f'<text x="{ox3 + 26}" y="{Y3(v) + 4:.1f}" text-anchor="end" font-size="10.5" fill="{QUIET}">{v}%</text>')
    o.append(f'<line x1="{ox3 + 30}" x2="{ox3 + W - 10}" y1="{Y3(100):.1f}" y2="{Y3(100):.1f}" stroke="{REF}" stroke-dasharray="3 3"/>')
    for d, lab in mons:
        o.append(f'<text x="{XT(ox3, day(d)):.1f}" y="{pB + 16}" text-anchor="middle" font-size="10.5" fill="{QUIET}">{lab}</text>')
    o.append('<path d="' + "".join(f'{"L" if i else "M"}{XT(ox3, day(r[1])):.1f} {Y3(r[3]):.1f}' for i, r in enumerate(fr)) + f'" fill="none" stroke="{INK}" stroke-width="1.5"/>')
    for r in robots:
        o.append(f'<circle cx="{XT(ox3, day(r[1])):.1f}" cy="{Y3(r[3]):.1f}" r="{4 if r[4] else 3}" fill="{dot(r)}"><title>{esc(r[0])} ({r[1]}): {r[3]}%</title></circle>')
    o.append("</svg>")
    return "\n".join(o), dict(avg=avg, speed=speed, fail=fail, months=months)

def chart_value():
    p = dict(start="2026-12-11", mins=22.2, halving=6.3, success=.96, inf=31.16, hw=2500, years=3, hwdrop=.03, hpy=4380, pers=20, wage=37.81)
    drop = 4
    rate = 3600 / p["pers"]
    hw = lambda t: p["hw"] * (1 - p["hwdrop"]) ** t / (p["hpy"] * p["years"])
    tph = lambda t: 60 / (p["mins"] / 2 ** (t * 12 / p["halving"]))  # success treated as solved (benchmark saturated)
    chh = lambda t: (p["inf"] / drop ** t + hw(t)) * rate / tph(t)
    lo, hi = 0.0, 3.0
    for _ in range(40):
        m = (lo + hi) / 2
        if chh(m) > p["wage"]: lo = m
        else: hi = m
    c = lo
    t0 = dt.date.fromisoformat(p["start"])
    def mon(t):
        d = t0 + dt.timedelta(days=t * 365.25)
        return f'{["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"][d.month - 1]} {d.year}'
    x0, x1, y0, y1 = 80, 590, 96, 300
    X = lambda t: x0 + t / 3 * (x1 - x0)
    Y = lambda v: y1 - (math.log10(v) + 1) / 5 * (y1 - y0)
    fmt = lambda v: f"${v / 1000:.1f}k" if v >= 1000 else (f"${round(v)}" if v >= 10 else f"${v:.2f}")
    o = [f'<svg viewBox="0 0 760 340" role="img" aria-label="A robot arm does an hour of a person’s work for less than their wage around early to mid 2028" font-size="12">',
         f'<text x="24" y="30" font-size="16" font-weight="600" fill="{INK}">4. A robot does an hour of a person\'s work for less than their wage around mid-2028</text>',
         f'<text x="24" y="52" font-size="12" fill="{QUIET}">Cost of a robot arm doing one hour of a person\'s work. Inference 4× cheaper a year.</text>']
    for v in (0.1, 1, 10, 100, 1000, 10000):
        lab = f"${v // 1000:g}k" if v >= 1000 else f"${v:g}"
        o += [f'<line x1="{x0}" x2="{x1}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="{GRID}"/>',
              f'<text x="{x0 - 8}" y="{Y(v) + 4:.1f}" text-anchor="end" fill="{QUIET}">{lab}</text>']
    o += [f'<line x1="{x0}" x2="{x1}" y1="{Y(p["wage"]):.1f}" y2="{Y(p["wage"]):.1f}" stroke="{REF}" stroke-dasharray="3 4"/>',
          f'<text x="{x1 + 8}" y="{Y(p["wage"]) + 4:.1f}" font-size="11.5" fill="{QUIET}">Person: {fmt(p["wage"])}/h</text>',
          f'<line x1="{x0}" x2="{x1}" y1="{y1}" y2="{y1}" stroke="{AXIS}"/>']
    for t in range(4):
        o.append(f'<text x="{X(t):.1f}" y="{y1 + 20}" text-anchor="middle" fill="{QUIET}">{mon(t)}</text>')
    pts = [i / 20 for i in range(61)]
    o += ['<path d="' + "".join(f'{"L" if i else "M"}{X(t):.1f} {Y(chh(t)):.1f}' for i, t in enumerate(pts)) + f'" fill="none" stroke="{ACCENT}" stroke-width="2"><title>Inference 4× cheaper a year: {fmt(chh(0))} per person-hour now, {fmt(chh(1))} in a year, {fmt(chh(2))} in two</title></path>',
          f'<circle cx="{X(c):.1f}" cy="{Y(p["wage"]):.1f}" r="5" fill="none" stroke="{ACCENT}" stroke-width="1.5"/>',
          f'<text x="{X(c) + 8:.1f}" y="{Y(p["wage"]) - 10:.1f}" font-size="11.5" fill="{ACCENT}">below the wage {mon(c)}</text>',
          f'<text x="{x1 + 8}" y="{Y(chh(3)) + 4:.1f}" font-size="11.5" fill="{ACCENT}">{drop}×/yr: {fmt(chh(3))}/h</text>',
          f'<text x="{X(0) + 8:.1f}" y="{Y(chh(0)) - 10:.1f}" font-size="11.5" fill="{INK}">Today: {fmt(chh(0))} per person-hour</text>',
          "</svg>"]
    return "\n".join(o), dict(today=chh(0), y1=chh(1), y3=chh(3), cross=mon(c))

if __name__ == "__main__":
    a, ia = chart_trends(); b, ib = chart_value()
    from pathlib import Path
    here = Path(__file__).resolve().parent
    (here / "chart_trends.svg").write_text(a)
    (here / "chart_value.svg").write_text(b)
    print(ia); print(ib)
