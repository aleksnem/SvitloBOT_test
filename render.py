"""Малює картинку: для кожного дня — смуга на 24 години, бурштинове = без світла.

Якщо графік дня змінився — під смугою тонка смужка «було» і текст, що саме змінилось.
Якщо графіка на завтра ще немає — замість смуги заглушка.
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

BG = "#1C1F26"        # фон
INK = "#DCDFE4"       # основний текст
MUTED = "#8A919C"     # дрібний текст
OFF = "#C9973F"       # немає світла (приглушений бурштин)
ON = "#2A3830"        # є світло (темний сіро-зелений)
GRID = "#1C1F26"
NOW = "#D9776C"       # позначка «зараз»
GOOD = "#86B98F"      # «відключень немає», «світло додали»
BAD = "#E0A458"       # «відключення додали»
OLD_OFF = "#6E5A36"   # смужка «було»: без світла
OLD_ON = "#262C29"    # смужка «було»: зі світлом
BADGE = "#3A3F4B"
PLACEHOLDER = "#2A2E37"


def _font(paths, size):
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _minutes(hhmm):
    h, m = map(int, hhmm.split(":"))
    return h * 60 + m


def _span(a, b):
    m0, m1 = _minutes(a), _minutes(b)
    return m0, (m1 if m1 > m0 else 1440)


def _fmt(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def _hours_text(total_min):
    h, m = divmod(total_min, 60)
    return f"{h} год" + (f" {m} хв" if m else "")


def _mask(intervals):
    off = [False] * 1440
    for a, b in intervals:
        m0, m1 = _span(a, b)
        for i in range(m0, m1):
            off[i] = True
    return off


def _runs(flags):
    out, start = [], None
    for i, f in enumerate(flags + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            out.append(f"{_fmt(start)}–{_fmt(i)}")
            start = None
    return out


def diff(old, new):
    """-> (додали відключення [..], скасували відключення [..])"""
    o, n = _mask(old), _mask(new)
    added = _runs([n[i] and not o[i] for i in range(1440)])
    removed = _runs([o[i] and not n[i] for i in range(1440)])
    return added, removed


def render(queue, schedule, today, prev=None, tomorrow=None):
    """
    schedule: [(date, [("06:30","11:30"), ...]), ...]
    prev:     {date: попередні intervals} — для днів, графік яких змінився
    tomorrow: дата завтра; якщо її немає в schedule — малюється заглушка
    -> PNG bytes
    """
    prev = prev or {}
    S = 2
    W = 1000
    left, right = 40, 40
    bar_x0, bar_x1 = left, W - right
    bar_w = bar_x1 - bar_x0
    bar_h = 56

    f_title = _font(FONT_BOLD_PATHS, 34 * S)
    f_day = _font(FONT_BOLD_PATHS, 24 * S)
    f_tick = _font(FONT_PATHS, 14 * S)
    f_small = _font(FONT_PATHS, 17 * S)
    f_small_b = _font(FONT_BOLD_PATHS, 17 * S)
    f_txt = _font(FONT_PATHS, 22 * S)
    f_txt_b = _font(FONT_BOLD_PATHS, 22 * S)

    rows = list(schedule)
    if tomorrow and all(d != tomorrow for d, _ in schedule):
        rows.append((tomorrow, None))  # None = графіка ще немає

    def row_height(day, intervals):
        if intervals is None:
            return 150
        h = 250
        if day in prev:
            added, removed = diff(prev[day], intervals)
            h += 44 + 30 * (bool(added) + bool(removed))
        return h

    top = 110
    H = top + sum(row_height(d, iv) for d, iv in rows) + 10
    img = Image.new("RGB", (W * S, H * S), BG)
    d = ImageDraw.Draw(img)

    def s(*v):
        return [x * S for x in v]

    def strip(intervals, height, on_col, off_col, radius):
        bar = Image.new("RGB", (bar_w * S, height * S), on_col)
        bd = ImageDraw.Draw(bar)
        for a, b in intervals:
            m0, m1 = _span(a, b)
            bd.rectangle([bar_w * m0 / 1440 * S, 0, bar_w * m1 / 1440 * S, height * S], fill=off_col)
        if height >= 30:
            for h in range(1, 24):
                x = bar_w * h / 24 * S
                bd.line([x, 0, x, height * S], fill=GRID, width=1 * S)
        mask = Image.new("L", bar.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, bar.size[0] - 1, bar.size[1] - 1], radius=radius * S, fill=255)
        return bar, mask

    d.text(s(left, 32), f"Черга {queue} — графік відключень", font=f_title, fill=INK)
    d.text(s(left, 76), "бурштинове — немає світла", font=f_tick, fill=MUTED)

    now = datetime.now(TZ)
    y = top
    for day, intervals in rows:
        rh = row_height(day, intervals)
        label = "Сьогодні" if day == today else "Завтра"
        head = f"{label} · {WEEKDAYS[day.weekday()]}, {day:%d.%m}"
        d.text(s(left, y), head, font=f_day, fill=INK)

        if intervals is None:
            by = y + 50
            d.rounded_rectangle(s(bar_x0, by, bar_x1, by + bar_h), radius=10 * S, fill=PLACEHOLDER)
            msg = "Графіка ще немає — надішлю, щойно з'явиться"
            mw = d.textlength(msg, font=f_small) / S
            d.text(s(bar_x0 + (bar_w - mw) / 2, by + 17), msg, font=f_small, fill=MUTED)
            y += rh
            continue

        if day in prev:
            hw = d.textlength(head + "  ", font=f_day) / S
            bt = "ОНОВЛЕНО"
            bw = d.textlength(bt, font=f_small_b) / S
            d.rounded_rectangle(s(left + hw, y + 2, left + hw + bw + 20, y + 30), radius=8 * S, fill=BADGE)
            d.text(s(left + hw + 10, y + 5), bt, font=f_small_b, fill=BAD)

        ty = y + 40
        for h in range(0, 25, 2):
            x = bar_x0 + bar_w * h / 24
            txt = f"{h:02d}"
            tw = d.textlength(txt, font=f_tick) / S
            d.text(s(x - tw / 2, ty), txt, font=f_tick, fill=MUTED)

        by = y + 74
        bar, mask = strip(intervals, bar_h, ON, OFF, 10)
        img.paste(bar, (bar_x0 * S, by * S), mask)
        total = sum(_span(a, b)[1] - _span(a, b)[0] for a, b in intervals)

        if day == today:
            now_min = now.hour * 60 + now.minute
            cuts = sorted({0, 1440, *[c for a, b in intervals for c in _span(a, b)]})
            seg0 = max(c for c in cuts if c <= now_min)
            seg1 = min(c for c in cuts if c > now_min)
            sx0 = bar_x0 + bar_w * seg0 / 1440
            sx1 = bar_x0 + bar_w * seg1 / 1440
            d.rounded_rectangle(s(sx0 - 3, by - 3, sx1 + 3, by + bar_h + 3), radius=8 * S, outline=INK, width=3 * S)

            x = bar_x0 + bar_w * now_min / 1440
            d.line(s(x, by, x, by + bar_h), fill=NOW, width=3 * S)
            a = 9
            d.polygon(s(x - a, by - 18, x + a, by - 18, x, by - 5), fill=NOW)
            d.polygon(s(x - a, by + bar_h + 18, x + a, by + bar_h + 18, x, by + bar_h + 5), fill=NOW)
            lbl = f"зараз {now:%H:%M}"
            lw = d.textlength(lbl, font=f_tick) / S
            lx = min(max(x - lw / 2, bar_x0), bar_x1 - lw)
            d.text(s(lx, by + bar_h + 21), lbl, font=f_tick, fill=NOW)

        ly = by + bar_h + (48 if day == today else 26)

        if day in prev:
            # тонка смужка попередньої версії
            old_y = ly - 4
            ob, om = strip(prev[day], 14, OLD_ON, OLD_OFF, 4)
            img.paste(ob, (bar_x0 * S, old_y * S), om)
            d.text(s(bar_x0, old_y + 18), "↑ так було до оновлення", font=f_tick, fill=MUTED)
            ly = old_y + 44

        if intervals:
            times = ",  ".join(f"{a}–{b}" for a, b in intervals)
            d.text(s(left, ly), "Без світла: ", font=f_txt_b, fill=INK)
            off_w = d.textlength("Без світла: ", font=f_txt_b) / S
            d.text(s(left + off_w, ly), times, font=f_txt, fill=INK)
        else:
            d.text(s(left, ly), "Відключень не заплановано", font=f_txt_b, fill=GOOD)
        d.text(s(left, ly + 32), f"Разом: {_hours_text(total)} без світла", font=f_tick, fill=MUTED)
        ly += 62

        if day in prev:
            added, removed = diff(prev[day], intervals)
            if added:
                d.text(s(left, ly), "▲ Додали відключення: " + ",  ".join(added), font=f_small, fill=BAD)
                ly += 30
            if removed:
                d.text(s(left, ly), "▼ Скасували відключення: " + ",  ".join(removed), font=f_small, fill=GOOD)
                ly += 30

        y += rh

    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
