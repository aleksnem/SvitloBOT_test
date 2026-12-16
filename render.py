"""Картинки графіка відключень.

style="detailed" — повна: шкала годин, лампочки, статистика, смужка «до оновлення».
style="compact"  — стисла: великий рядок «Зараз», час прямо в блоках, без зайвого.
"""
import io
from datetime import datetime
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

TZ = ZoneInfo("Europe/Kyiv")
FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
]
FONT_BOLD_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]
WEEKDAYS = ["Понеділок", "Вівторок", "Середа", "Четвер", "Пʼятниця", "Субота", "Неділя"]

BG = "#1C1F26"
CARD = "#232731"
INK = "#DCDFE4"
MUTED = "#8A919C"
OFF = "#C9973F"        # немає світла
OFF_INK = "#6B4F1F"    # лампочка і текст на бурштиновому
ON = "#2E4236"         # є світло
ON_MARK = "#5E8A6B"    # маркер «є світло» у статистиці (світліший, щоб видно на фоні)
GRID = "#1C1F26"
NOW = "#D9776C"
GOOD = "#86B98F"
BAD = "#E0A458"
OLD_OFF = "#6E5A36"
OLD_ON = "#2A322D"
BADGE = "#3A3F4B"
PLACEHOLDER = "#2A2E37"

S = 2  # масштаб для чіткості на телефоні
W = 1000
LEFT = 40
BAR_X0, BAR_X1 = LEFT, W - LEFT
BAR_W = BAR_X1 - BAR_X0


def _font(paths, size):
    for p in paths:
        try:
            return ImageFont.truetype(p, size * S)
        except OSError:
            continue
    return ImageFont.load_default(size * S)


def F(size, bold=False):
    return _font(FONT_BOLD_PATHS if bold else FONT_PATHS, size)


def sc(*v):
    return [x * S for x in v]


def _minutes(hhmm):
    h, m = map(int, hhmm.split(":"))
    return h * 60 + m


def _span(a, b):
    m0, m1 = _minutes(a), _minutes(b)
    return m0, (m1 if m1 > m0 else 1440)


def _fmt(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def _dur(total_min):
    h, m = divmod(total_min, 60)
    if h and m:
        return f"{h} год {m} хв"
    return f"{h} год" if h else f"{m} хв"


def _mask(intervals):
    off = [False] * 1440
    for a, b in intervals:
        m0, m1 = _span(a, b)
        for i in range(m0, m1):
            off[i] = True
    return off


def _runs(flags):
    out, start = [], None
    for i, f in enumerate(list(flags) + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            out.append((start, i))
            start = None
    return out


def diff(old, new):
    """-> (додали відключення [..], скасували [..]) — використовується в тексті повідомлення."""
    o, n = _mask(old), _mask(new)
    fmt = lambda runs: [f"{_fmt(a)}–{_fmt(b)}" for a, b in runs]
    return (fmt(_runs([n[i] and not o[i] for i in range(1440)])),
            fmt(_runs([o[i] and not n[i] for i in range(1440)])))


def stats(intervals):
    off = sum(1 for x in _mask(intervals) if x)
    return 1440 - off, off, len(_runs(_mask(intervals)))


def now_status(schedule, now):
    """-> (є світло?, текст) для рядка «Зараз»."""
    by_day = {d: _mask(iv) for d, iv in schedule}
    today = now.date()
    if today not in by_day:
        return None
    m = now.hour * 60 + now.minute
    today_mask = by_day[today]
    tomorrow = next((d for d in by_day if d > today), None)
    cur = today_mask[m]
    for i in range(m + 1, 1440):
        if today_mask[i] != cur:
            t = _fmt(i)
            return (not cur, f"Зараз немає світла · увімкнуть о {t}" if cur else f"Зараз є світло · до {t}")
    # стан тягнеться до кінця дня — дивимось завтра
    if tomorrow is not None:
        tm = by_day[tomorrow]
        for i in range(1440):
            if tm[i] != cur:
                t = _fmt(i)
                if i == 0:
                    t = "00:00"
                return (not cur, f"Зараз немає світла · увімкнуть о {t}" if cur
                        else f"Зараз є світло · до {t} завтра")
    if cur:
        return (False, "Зараз немає світла · до кінця доби")
    return (True, "Зараз є світло · відключень більше не заплановано")


# ───────────── малювання ─────────────

_ICON_CACHE = {}


def _bulb_icon(size, color, bg):
    """Перекреслена лампочка, намальована у 8× і зменшена — гладкі краї."""
    key = (size, color, bg)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    k = 8
    n = size * S * k
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    g = ImageDraw.Draw(im)
    u = n / 24  # сітка 24×24, як у звичайних іконках
    lw = round(1.9 * u)
    # колба
    g.ellipse([5.5 * u, 2 * u, 18.5 * u, 15 * u], outline=color, width=lw)
    # шийка і цоколь
    g.line([9 * u, 14.2 * u, 9 * u, 17.5 * u], fill=color, width=lw)
    g.line([15 * u, 14.2 * u, 15 * u, 17.5 * u], fill=color, width=lw)
    g.line([9 * u, 17.6 * u, 15 * u, 17.6 * u], fill=color, width=lw)
    g.line([10 * u, 20.6 * u, 14 * u, 20.6 * u], fill=color, width=lw)
    # закреслення з «прорізом» кольору фону
    g.line([3 * u, 3 * u, 21 * u, 21 * u], fill=bg, width=lw * 3)
    g.line([3 * u, 3 * u, 21 * u, 21 * u], fill=color, width=lw)
    icon = im.resize((size * S, size * S), Image.LANCZOS)
    _ICON_CACHE[key] = icon
    return icon


def bulb(img, cx, cy, size, color, bg):
    icon = _bulb_icon(size, color, bg)
    img.paste(icon, (round((cx - size / 2) * S), round((cy - size / 2) * S)), icon)


GRID_ON = "#263529"
GRID_OFF = "#B5852F"


def strip(intervals, height, on_col, off_col, radius, grid=False):
    bar = Image.new("RGB", (BAR_W * S, height * S), on_col)
    bd = ImageDraw.Draw(bar)
    hx = lambda h: BAR_W * h / 24 * S
    if grid:
        for h in range(1, 24):
            bd.line([hx(h), 0, hx(h), height * S], fill=GRID_ON, width=1 * S)
    for a, b in intervals:
        m0, m1 = _span(a, b)
        x0, x1 = BAR_W * m0 / 1440 * S, BAR_W * m1 / 1440 * S
        bd.rectangle([x0, 0, x1, height * S], fill=off_col)
        if grid:
            for h in range(1, 24):
                if x0 < hx(h) < x1:
                    bd.line([hx(h), 0, hx(h), height * S], fill=GRID_OFF, width=1 * S)
    mask = Image.new("L", bar.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, bar.size[0] - 1, bar.size[1] - 1], radius=radius * S, fill=255)
    return bar, mask


def now_marker(d, by, bar_h, now, label=True, full=True):
    x = BAR_X0 + BAR_W * (now.hour * 60 + now.minute) / 1440
    a = 9
    if not full:  # стисла: лише стрілка згори і коротка риска, щоб не закривати час у блоці
        d.polygon(sc(x - a - 1, by - 20, x + a + 1, by - 20, x, by - 4), fill=NOW)
        d.line(sc(x, by, x, by + 10), fill=NOW, width=3 * S)
        return
    d.line(sc(x, by, x, by + bar_h), fill=NOW, width=3 * S)
    d.polygon(sc(x - a, by - 18, x + a, by - 18, x, by - 5), fill=NOW)
    d.polygon(sc(x - a, by + bar_h + 18, x + a, by + bar_h + 18, x, by + bar_h + 5), fill=NOW)
    if label:
        f = F(14)
        lbl = f"зараз {now:%H:%M}"
        lw = d.textlength(lbl, font=f) / S
        lx = min(max(x - lw / 2, BAR_X0), BAR_X1 - lw)
        d.text(sc(lx, by + bar_h + 21), lbl, font=f, fill=NOW)


def current_frame(d, intervals, by, bar_h, now):
    m = now.hour * 60 + now.minute
    cuts = sorted({0, 1440, *[c for a, b in intervals for c in _span(a, b)]})
    seg0 = max(c for c in cuts if c <= m)
    seg1 = min(c for c in cuts if c > m)
    x0 = BAR_X0 + BAR_W * seg0 / 1440
    x1 = BAR_X0 + BAR_W * seg1 / 1440
    d.rounded_rectangle(sc(x0 - 3, by - 3, x1 + 3, by + bar_h + 3), radius=8 * S, outline=INK, width=3 * S)


def status_pill(d, y, status, size=24, pad=14):
    has_light, text = status
    f = F(size, True)
    col = GOOD if has_light else BAD
    tw = d.textlength(text, font=f) / S
    h = size + pad * 2 - 4
    d.rounded_rectangle(sc(LEFT, y, LEFT + tw + 2 * pad + 30, y + h), radius=h / 2 * S, fill=CARD)
    d.ellipse(sc(LEFT + pad, y + h / 2 - 7, LEFT + pad + 14, y + h / 2 + 7), fill=col)
    d.text(sc(LEFT + pad + 26, y + pad - 3), text, font=f, fill=INK)
    return h


def day_label(day, today):
    return ("Сьогодні" if day == today else "Завтра") + f" · {WEEKDAYS[day.weekday()]}, {day:%d.%m}"


def badge(d, x, y, text="ОНОВЛЕНО"):
    f = F(15, True)
    w = d.textlength(text, font=f) / S
    d.rounded_rectangle(sc(x, y, x + w + 18, y + 26), radius=7 * S, fill=BADGE)
    d.text(sc(x + 9, y + 4), text, font=f, fill=BAD)


def _rows(schedule, tomorrow):
    rows = list(schedule)
    if tomorrow and all(d != tomorrow for d, _ in schedule):
        rows.append((tomorrow, None))
    return rows


def _png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def stats_row(img, d, x, sy, iv, size=17, short=False):
    """■ Є світло 12 год   ■ Немає 12 год   ⦸ Відключень 4"""
    on_m, off_m, cnt = stats(iv)
    fs, fb = F(size), F(size, True)
    m = round(size * 0.95)  # розмір маркера
    labels = (("Є", "Немає", "відкл.") if short else ("Є світло", "Немає", "Відключень"))
    items = (("on", labels[0], _dur(on_m)), ("off", labels[1], _dur(off_m)), ("cnt", labels[2], str(cnt)))
    for kind, label, value in items:
        my = sy + (size * 1.2 - m) / 2
        if kind == "on":
            d.rounded_rectangle(sc(x, my, x + m, my + m), radius=4 * S, fill=ON_MARK)
        elif kind == "off":
            d.rounded_rectangle(sc(x, my, x + m, my + m), radius=4 * S, fill=OFF)
        else:
            bulb(img, x + m / 2 + 1, my + m / 2, m + 6, MUTED, BG)
        x += m + 10
        if kind == "cnt" and short:
            d.text(sc(x, sy), value + " ", font=fb, fill=INK)
            x += d.textlength(value + " ", font=fb) / S
            d.text(sc(x, sy), label, font=fs, fill=MUTED)
            x += d.textlength(label, font=fs) / S + size * 2
            continue
        d.text(sc(x, sy), label + " ", font=fs, fill=MUTED)
        x += d.textlength(label + " ", font=fs) / S
        d.text(sc(x, sy), value, font=fb, fill=INK)
        x += d.textlength(value, font=fb) / S + size * 2


# ───────────── детальна ─────────────

def render_detailed(queue, schedule, today, prev, tomorrow, now):
    rows = _rows(schedule, tomorrow)
    status = now_status(schedule, now)

    def row_h(day, iv):
        if iv is None:
            return 140
        return (270 if day == today else 246) + (52 if day in prev else 0)

    top = 96 + (70 if status else 0)
    H = top + sum(row_h(d, iv) for d, iv in rows) + 6
    img = Image.new("RGB", (W * S, H * S), BG)
    d = ImageDraw.Draw(img)

    d.text(sc(LEFT, 30), f"Черга {queue}", font=F(34, True), fill=INK)
    d.text(sc(LEFT + d.textlength(f"Черга {queue}  ", font=F(34, True)) / S, 44),
           "графік відключень", font=F(18), fill=MUTED)
    if status:
        status_pill(d, 94, status)

    y = top
    bar_h = 56
    for day, iv in rows:
        head = day_label(day, today)
        d.text(sc(LEFT, y), head, font=F(24, True), fill=INK)
        if iv is None:
            by = y + 48
            d.rounded_rectangle(sc(BAR_X0, by, BAR_X1, by + bar_h), radius=10 * S, fill=PLACEHOLDER)
            msg = "Графіка ще немає — надішлю, щойно з'явиться"
            mw = d.textlength(msg, font=F(17)) / S
            d.text(sc(BAR_X0 + (BAR_W - mw) / 2, by + 17), msg, font=F(17), fill=MUTED)
            y += row_h(day, iv)
            continue
        if day in prev:
            badge(d, LEFT + d.textlength(head + "  ", font=F(24, True)) / S, y + 2)

        for h in range(0, 25, 2):
            x = BAR_X0 + BAR_W * h / 24
            t = f"{h:02d}"
            d.text(sc(x - d.textlength(t, font=F(14)) / S / 2, y + 40), t, font=F(14), fill=MUTED)

        by = y + 74
        bar, mask = strip(iv, bar_h, ON, OFF, 10, grid=True)
        img.paste(bar, (BAR_X0 * S, by * S), mask)
        for a, b in iv:  # лампочка в кожному блоці від години
            m0, m1 = _span(a, b)
            if m1 - m0 >= 60:
                cx = BAR_X0 + BAR_W * (m0 + m1) / 2 / 1440
                d.rectangle(sc(cx - 17, by + 6, cx + 17, by + bar_h - 6), fill=OFF)  # прибрати сітку під значком
                bulb(img, cx, by + bar_h / 2, 30, OFF_INK, OFF)

        is_today = day == today
        if is_today:
            current_frame(d, iv, by, bar_h, now)
            now_marker(d, by, bar_h, now)
        ly = by + bar_h + (46 if is_today else 22)

        if day in prev:
            d.text(sc(BAR_X0, ly), "до оновлення", font=F(13), fill=MUTED)
            ob, om = strip(prev[day], 12, OLD_ON, OLD_OFF, 4)
            img.paste(ob, (BAR_X0 * S, (ly + 20) * S), om)
            ly += 52

        if iv:
            lbl = "Без світла: "
            d.text(sc(LEFT, ly), lbl, font=F(21, True), fill=INK)
            d.text(sc(LEFT + d.textlength(lbl, font=F(21, True)) / S, ly),
                   ",  ".join(f"{a}–{b}" for a, b in iv), font=F(21), fill=INK)
        else:
            d.text(sc(LEFT, ly), "Відключень не заплановано", font=F(21, True), fill=GOOD)

        stats_row(img, d, LEFT, ly + 40, iv, size=17)

        y += row_h(day, iv)

    return _png(img)


# ───────────── стисла ─────────────

def render_compact(queue, schedule, today, prev, tomorrow, now):
    rows = _rows(schedule, tomorrow)
    status = now_status(schedule, now)
    bar_h = 64
    row_h = 226
    top = 30 + (86 if status else 44)
    H = top + row_h * len(rows) - 10
    img = Image.new("RGB", (W * S, H * S), BG)
    d = ImageDraw.Draw(img)

    if status:
        status_pill(d, 26, status, size=30, pad=16)
        q = f"черга {queue}"
        d.text(sc(BAR_X1 - d.textlength(q, font=F(18)) / S, 44), q, font=F(18), fill=MUTED)
    else:
        d.text(sc(LEFT, 26), f"Черга {queue}", font=F(26, True), fill=INK)

    y = top
    for day, iv in rows:
        head = ("Сьогодні" if day == today else "Завтра") + f", {day:%d.%m}"
        d.text(sc(LEFT, y), head, font=F(22, True), fill=INK)
        if iv is not None and day in prev:
            badge(d, LEFT + d.textlength(head + "  ", font=F(22, True)) / S, y)
        by = y + 38
        if iv is None:
            d.rounded_rectangle(sc(BAR_X0, by, BAR_X1, by + bar_h), radius=12 * S, fill=PLACEHOLDER)
            msg = "Графіка ще немає"
            mw = d.textlength(msg, font=F(20)) / S
            d.text(sc(BAR_X0 + (BAR_W - mw) / 2, by + 20), msg, font=F(20), fill=MUTED)
            y += row_h
            continue

        bar, mask = strip(iv, bar_h, ON, OFF, 12)
        img.paste(bar, (BAR_X0 * S, by * S), mask)
        for h in (6, 12, 18):  # орієнтири: короткі засічки зверху і знизу, щоб не перекривати час у блоках
            x = BAR_X0 + BAR_W * h / 24
            d.line(sc(x, by, x, by + 12), fill=BG, width=2 * S)
            d.line(sc(x, by + bar_h - 12, x, by + bar_h), fill=BG, width=2 * S)
        for h in (0, 6, 12, 18, 24):  # і підписи під нею
            x = BAR_X0 + BAR_W * h / 24
            t = f"{h:02d}:00"
            tw = d.textlength(t, font=F(14)) / S
            tx = min(max(x - tw / 2, BAR_X0), BAR_X1 - tw)
            d.text(sc(tx, by + bar_h + 6), t, font=F(14), fill=MUTED)
        for a, b in iv:  # час прямо в блоці, якщо влазить
            m0, m1 = _span(a, b)
            w = BAR_W * (m1 - m0) / 1440
            cx = BAR_X0 + BAR_W * (m0 + m1) / 2 / 1440
            for txt, f in ((f"{_fmt(m0)}–{_fmt(m1)}", F(20, True)),
                           (f"з {_fmt(m0)}", F(20, True)), (f"з {_fmt(m0)}", F(16, True))):
                tw = d.textlength(txt, font=f) / S
                if tw + 12 <= w:
                    d.text(sc(cx - tw / 2, by + bar_h / 2 - 12), txt, font=f, fill="#2A1F0C")
                    break
        if day == today:
            now_marker(d, by, bar_h, now, label=False, full=False)

        if iv:
            stats_row(img, d, LEFT, by + bar_h + 36, iv, size=22, short=True)
            d.text(sc(LEFT, by + bar_h + 74), "Без світла:  " + ",  ".join(f"{a}–{b}" for a, b in iv),
                   font=F(16), fill=MUTED)
        else:
            d.text(sc(LEFT, by + bar_h + 36), "Відключень не заплановано", font=F(22, True), fill=GOOD)
        y += row_h

    return _png(img)


def render(queue, schedule, today, prev=None, tomorrow=None, style="detailed", now=None):
    """
    schedule: [(date, [("06:30","11:30"), ...]), ...]
    prev:     {date: попередні intervals} — для днів, графік яких змінився
    tomorrow: дата завтра; якщо її немає в schedule — малюється заглушка (None = не показувати)
    style:    "detailed" або "compact"
    -> PNG bytes
    """
    now = now or datetime.now(TZ)
    fn = render_compact if style == "compact" else render_detailed
    return fn(queue, schedule, today, prev or {}, tomorrow, now)
