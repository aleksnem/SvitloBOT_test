"""
Бот графіку відключень для однієї черги.

Читає публічну веб-версію каналу (https://t.me/s/<канал>) — без акаунта і без userbot,
знаходить пости з ГПВ на сьогодні/завтра, вирізає рядок своєї черги,
малює картинку і шле її через звичайного Telegram-бота в чат/канал.

Налаштування — через змінні оточення (у GitHub це Secrets / Variables):
  BOT_TOKEN   — токен бота від @BotFather
  CHAT_ID     — куди слати: ваш id або id приватного каналу (-100...)
  QUEUE       — черга, напр. 6.2
  SUBSCRIBERS — (необов'язково) додаткові отримувачі, кожен зі своєю чергою:
                "id=черга, id=черга", напр. "123456789=3.1, -1001234567890=2.2"
  CHANNEL     — канал-джерело, за замовчуванням zoe_alarm
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from render import diff, render

TZ = ZoneInfo("Europe/Kyiv")
CHANNEL = os.environ.get("CHANNEL", "zoe_alarm")
QUEUE = os.environ.get("QUEUE", "6.2")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
CHAT_ID = os.environ.get("CHAT_ID", "")
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")

MONTHS = {
    "січня": 1, "лютого": 2, "березня": 3, "квітня": 4, "травня": 5, "червня": 6,
    "липня": 7, "серпня": 8, "вересня": 9, "жовтня": 10, "листопада": 11, "грудня": 12,
}
# дата у будь-якому місці поста: «ГПВ на 13 Грудня», «15 Грудня по Запорізькій області...»
DATE_RE = re.compile(r"(?<!\d)(\d{1,2})\s+(" + "|".join(MONTHS) + r")", re.IGNORECASE)
# запасний варіант: «15.12»
DATE_NUM_RE = re.compile(r"(?<![\d.:])(\d{1,2})\.(\d{2})(?![\d.:])")
TOPIC_RE = re.compile(r"ГПВ|погодинн", re.IGNORECASE)
INTERVAL_RE = re.compile(r"(\d{1,2}:\d{2})\s*[-–—]\s*(\d{1,2}:\d{2})")


def parse_post(text: str, queue: str, ref_year: int):
    """Повертає (дата, [(від, до), ...]) або None, якщо пост не про ГПВ або без нашої черги."""
    if not TOPIC_RE.search(text):
        return None
    m = DATE_RE.search(text)
    if m:
        day, month = int(m.group(1)), MONTHS[m.group(2).lower()]
    else:
        m = DATE_NUM_RE.search(text)
        if not m or not 1 <= int(m.group(2)) <= 12:
            return None
        day, month = int(m.group(1)), int(m.group(2))
    line = re.search(rf"^\s*{re.escape(queue)}\s*:\s*(.*)$", text, re.MULTILINE)
    if not line:
        return None
    intervals = INTERVAL_RE.findall(line.group(1))  # порожньо = світло весь день
    year = ref_year
    # пост наприкінці грудня про 1 січня і навпаки
    now = datetime.now(TZ)
    if now.month == 12 and month == 1:
        year += 1
    elif now.month == 1 and month == 12:
        year -= 1
    return datetime(year, month, day).date(), intervals


def fetch_posts(channel: str, pages: int = 3):
    """Останні ~60 постів з веб-версії каналу: [(id, текст)] від старих до нових."""
    posts, before = {}, None
    for _ in range(pages):
        url = f"https://t.me/s/{channel}" + (f"?before={before}" if before else "")
        html = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"}).text
        soup = BeautifulSoup(html, "html.parser")
        ids = []
        for msg in soup.select("div.tgme_widget_message[data-post]"):
            post_id = int(msg["data-post"].split("/")[-1])
            ids.append(post_id)
            body = msg.select_one("div.tgme_widget_message_text")
            if not body:
                continue
            for br in body.find_all("br"):
                br.replace_with("\n")
            posts[post_id] = body.get_text()
        if not ids:
            break
        before = min(ids)
    return sorted(posts.items())


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def caption(queue, schedule, prev, tomorrow):
    today = datetime.now(TZ).date()
    lines = [f"<b>Черга {queue}</b>"]
    for d, intervals in schedule:
        label = "Сьогодні" if d == today else "Завтра"
        mark = " · <b>оновлено</b>" if d in prev else ""
        lines.append(f"\n<b>{label}, {d:%d.%m}</b>{mark}")
        if intervals:
            lines += [f"🔴 {a} – {b}" for a, b in intervals]
        else:
            lines.append("🟢 Без відключень")
        if d in prev:
            added, removed = diff(prev[d], intervals)
            if added:
                lines.append("➕ додали: " + ", ".join(added))
            if removed:
                lines.append("➖ скасували: " + ", ".join(removed))
    if all(d != tomorrow for d, _ in schedule):
        lines.append(f"\n<i>Завтра, {tomorrow:%d.%m}: графіка ще немає</i>")
    return "\n".join(lines)


def send_photo(chat_id, png_bytes, text):
    r = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto",
        data={"chat_id": chat_id, "caption": text, "parse_mode": "HTML"},
        files={"photo": ("grafik.png", png_bytes, "image/png")},
        timeout=60,
    )
    r.raise_for_status()


def subscribers():
    """[(chat_id, queue), ...] — основний отримувач + SUBSCRIBERS."""
    subs = []
    if CHAT_ID:
        subs.append((CHAT_ID.strip(), QUEUE.strip()))
    for item in re.split(r"[,;\n]+", os.environ.get("SUBSCRIBERS", "")):
        if "=" in item:
            chat, queue = item.split("=", 1)
            subs.append((chat.strip(), queue.strip()))
    return subs or [("", QUEUE)]  # без отримувачів — режим перевірки (preview.png)


def process(chat_id, queue, posts, today, wanted, sub_state):
    """Обробляє одного отримувача. Повертає новий стан або None, якщо нічого не слали."""
    latest = {}  # дата -> intervals з найновішого поста про цю дату
    for text in posts:
        parsed = parse_post(text, queue, today.year)
        if parsed and parsed[0] in wanted:
            latest[parsed[0]] = parsed[1]  # пости йдуть від старих до нових — новіший перезапише

    sent = sub_state.get("days", {})  # дата -> intervals, які вже надсилали
    # якщо пост про день уже зник з веб-версії каналу — беремо те, що надсилали раніше
    for d in wanted:
        if d not in latest and d.isoformat() in sent:
            latest[d] = [tuple(i) for i in sent[d.isoformat()]]

    schedule = [(d, latest[d]) for d in wanted if d in latest]
    if not schedule:
        print(f"[{queue}] графіка на сьогодні/завтра поки немає")
        return None

    current = {d.isoformat(): [list(i) for i in iv] for d, iv in schedule}
    prev = {d: [tuple(i) for i in sent[d.isoformat()]]
            for d, _ in schedule
            if d.isoformat() in sent and sent[d.isoformat()] != current[d.isoformat()]}
    new_days = [d for d, _ in schedule if d.isoformat() not in sent]
    new_day_started = sub_state.get("today") != today.isoformat()

    if not prev and not new_days and not new_day_started:
        print(f"[{queue}] без змін")
        return None

    png = render(queue, schedule, today, prev=prev, tomorrow=wanted[1])
    text = caption(queue, schedule, prev, wanted[1])
    if BOT_TOKEN and chat_id:
        send_photo(chat_id, png, text)
        print(f"[{queue}] надіслано в {chat_id}")
    else:
        with open(f"preview-{queue}.png", "wb") as f:
            f.write(png)
        print(text)
        print(f"[{queue}] BOT_TOKEN/CHAT_ID не задано — збережено preview-{queue}.png")

    keep = {k: v for k, v in sent.items() if k >= today.isoformat()}
    keep.update(current)
    return {"today": today.isoformat(), "days": keep}


def main():
    today = datetime.now(TZ).date()
    wanted = [today, today + timedelta(days=1)]
    posts = [text for _, text in fetch_posts(CHANNEL)]

    state = load_state()
    if "days" in state:  # стан зі старої версії (один отримувач) — переносимо
        state = {"subs": {f"{CHAT_ID.strip()}|{QUEUE.strip()}": state}}
    subs_state = state.get("subs", {})

    failed = False
    for chat_id, queue in subscribers():
        key = f"{chat_id}|{queue}"
        try:
            new = process(chat_id, queue, posts, today, wanted, subs_state.get(key, {}))
        except Exception as e:  # помилка одного отримувача не зупиняє інших
            print(f"[{queue}] помилка для {chat_id}: {e}")
            failed = True
            continue
        if new:
            subs_state[key] = new
            save_state({"subs": subs_state})  # зберігаємо одразу, щоб не задублювати
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
