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
  STYLE       — (необов'язково) стиль для CHAT_ID і SUBSCRIBERS: detailed | compact | text
  WORKER_URL  — (необов'язково) адреса Cloudflare Worker з меню; звідти береться список друзів
  SHARED_SECRET — пароль для доступу до WORKER_URL
  FORCE_CHAT  — (задає кнопка «Мій графік зараз») надіслати графік цьому id негайно
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from render import now_status, render, stats

TZ = ZoneInfo("Europe/Kyiv")
CHANNEL = os.environ.get("CHANNEL", "zoe_alarm")
QUEUE = os.environ.get("QUEUE", "6.2")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
CHAT_ID = os.environ.get("CHAT_ID", "")
WORKER_URL = os.environ.get("WORKER_URL", "").rstrip("/")
SHARED_SECRET = os.environ.get("SHARED_SECRET", "")
FORCE_CHAT = os.environ.get("FORCE_CHAT", "").strip()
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


# Зміни стану за цей запуск. Їх зливає з найсвіжішим state.json скрипт merge_state.py,
# тому одночасні запуски (розклад + кнопка «зараз») не перетирають один одного.
UPDATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state_update.json")
UPDATE = {"set": {}, "drop": []}


def record(subs_state, key, value=None, drop=False):
    if drop:
        subs_state.pop(key, None)
        UPDATE["drop"].append(key)
    else:
        subs_state[key] = value
        UPDATE["set"][key] = value
    save_state({"subs": subs_state})
    with open(UPDATE_FILE, "w", encoding="utf-8") as f:
        json.dump(UPDATE, f, ensure_ascii=False, indent=2)


WD = ["пн", "вт", "ср", "чт", "пт", "сб", "нд"]
DEFAULTS = {"style": "detailed", "days": "both", "sound": "all", "caption": "short"}


def _dur(m):
    h, mm = divmod(m, 60)
    return (f"{h} год {mm} хв" if h and mm else f"{h} год" if h else f"{mm} хв")


def message_text(queue, schedule, prev, tomorrow, now):
    """Повний текст: для стилю «тільки текст» і для повного підпису під картинкою."""
    today = now.date()
    lines = [f"⚡ <b>Черга {queue}</b>"]
    st = now_status(schedule, now)
    if st:
        lines.append(("🟢 " if st[0] else "🟠 ") + st[1])
    for d, intervals in schedule:
        label = "Сьогодні" if d == today else "Завтра"
        mark = " · ⚠️ оновлено" if d in prev else ""
        lines.append(f"\n📅 <b>{label}, {WD[d.weekday()]} {d:%d.%m}</b>{mark}")
        if intervals:
            lines += [f"🔴 {a} – {b}" for a, b in intervals]
        else:
            lines.append("🟢 Відключень не заплановано")
        on_m, off_m, cnt = stats(intervals)
        lines.append(f"🟩 Є {_dur(on_m)} · 🟧 Немає {_dur(off_m)} · {cnt} відкл.")
    if tomorrow and all(d != tomorrow for d, _ in schedule):
        lines.append(f"\n📅 <b>Завтра, {WD[tomorrow.weekday()]} {tomorrow:%d.%m}</b>\n<i>Графіка ще немає</i>")
    return "\n".join(lines)


def short_caption(queue, schedule, prev, now, new_days=()):
    today = now.date()
    text = f"⚡ <b>Черга {queue}</b>"
    if any(d > today for d in new_days):
        text += " · 🆕 з'явився графік на завтра"
    if prev:
        which = " і ".join("сьогодні" if d == today else "завтра" for d in sorted(prev))
        text += f" · ⚠️ графік на {which} оновлено"
    return text


def quiet(sound, now):
    """Чи слати без звуку: silent — завжди, night — з 23:00 до 07:00."""
    return sound == "silent" or (sound == "night" and (now.hour >= 23 or now.hour < 7))


class ChatGone(Exception):
    """Людина заблокувала бота, видалила акаунт або бота прибрали з каналу — слати нема куди."""


def tg(method, data, files=None):
    r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", data=data, files=files, timeout=60)
    if r.ok:
        return
    try:
        desc = r.json().get("description", r.text)
    except ValueError:
        desc = r.text
    gone = ("blocked", "deactivated", "chat not found", "kicked", "not a member", "PEER_ID_INVALID",
            "have no rights", "CHAT_WRITE_FORBIDDEN", "bot can't initiate")
    if r.status_code == 403 or any(g.lower() in desc.lower() for g in gone):
        raise ChatGone(desc)
    raise RuntimeError(f"Telegram {r.status_code}: {desc}")


def report_gone(chat_id, reason):
    """Повідомити Worker'у, що людина недоступна: він зупинить їй розсилку і напише адміну."""
    if not WORKER_URL:
        return
    try:
        requests.post(f"{WORKER_URL}/left", headers={"X-Key": SHARED_SECRET},
                      json={"chat_id": chat_id, "reason": reason}, timeout=30)
    except Exception as e:
        print(f"Не вдалося повідомити Worker: {e}")


WORKER_OK = True  # чи вдалося отримати список з Worker у цьому запуску


def subscribers():
    """Список отримувачів (dict): основний CHAT_ID, SUBSCRIBERS і друзі з меню (Worker)."""
    global WORKER_OK
    base = {**DEFAULTS, "style": os.environ.get("STYLE", "") or DEFAULTS["style"], "caption": "full"}
    subs = {}
    if CHAT_ID:
        subs[CHAT_ID.strip()] = {**base, "chat_id": CHAT_ID.strip(), "queue": QUEUE.strip()}
    for item in re.split(r"[,;\n]+", os.environ.get("SUBSCRIBERS", "")):
        if "=" in item:
            chat, queue = (x.strip() for x in item.split("=", 1))
            subs[chat] = {**base, "chat_id": chat, "queue": queue}
    if WORKER_URL:
        try:
            r = requests.get(f"{WORKER_URL}/subscribers", headers={"X-Key": SHARED_SECRET}, timeout=30)
            r.raise_for_status()
            for u in r.json():  # налаштування з меню важливіші за SUBSCRIBERS
                cid = str(u["chat_id"])
                subs[cid] = {**DEFAULTS, **{k: v for k, v in u.items() if v}, "chat_id": cid, "src": "menu"}
        except Exception as e:
            print(f"Не вдалося отримати список з Worker: {e}")
            WORKER_OK = False
    return list(subs.values())


def days_for(sub, today):
    return [today] if sub.get("days") == "today" else [today, today + timedelta(days=1)]


def build(queue, posts, today, wanted, sub_state):
    """-> (schedule, prev, current) для однієї черги."""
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
    current = {d.isoformat(): [list(i) for i in iv] for d, iv in schedule}
    prev = {d: [tuple(i) for i in sent[d.isoformat()]]
            for d, _ in schedule
            if d.isoformat() in sent and sent[d.isoformat()] != current[d.isoformat()]}
    return schedule, prev, current


def deliver(sub, schedule, prev, wanted, now, silent, new_days=()):
    queue = sub["queue"]
    tomorrow = wanted[1] if len(wanted) > 1 else None
    full = message_text(queue, schedule, prev, tomorrow, now)
    chat_id = sub["chat_id"]
    if sub["style"] == "text":
        if BOT_TOKEN and chat_id:
            tg("sendMessage", {"chat_id": chat_id, "text": full, "parse_mode": "HTML",
                               "disable_notification": silent})
        else:
            print(full)
        return
    png = render(queue, schedule, now.date(), prev=prev, tomorrow=tomorrow,
                 style="compact" if sub["style"] == "compact" else "detailed", now=now)
    cap = full if sub.get("caption") == "full" else short_caption(queue, schedule, prev, now, new_days)
    if BOT_TOKEN and chat_id:
        tg("sendPhoto", {"chat_id": chat_id, "caption": cap, "parse_mode": "HTML",
                         "disable_notification": silent},
           files={"photo": ("grafik.png", png, "image/png")})
    else:
        name = f"preview-{queue}-{sub['style']}.png"
        with open(name, "wb") as f:
            f.write(png)
        print(cap, f"\n→ {name}")


def process(sub, posts, now, sub_state):
    """Звичайна перевірка одного отримувача. Повертає новий стан або None, якщо нічого не слали."""
    today = now.date()
    wanted = days_for(sub, today)
    schedule, prev, current = build(sub["queue"], posts, today, wanted, sub_state)
    if not schedule:
        print(f"[{sub['queue']}] графіка поки немає")
        return None

    sent = sub_state.get("days", {})
    new_days = [d for d, _ in schedule if d.isoformat() not in sent]
    new_day_started = sub_state.get("today") != today.isoformat()
    if not prev and not new_days and not new_day_started:
        print(f"[{sub['queue']}] без змін")
        return None

    deliver(sub, schedule, prev, wanted, now, quiet(sub.get("sound"), now), new_days)
    print(f"[{sub['queue']}] надіслано в {sub['chat_id']} ({sub['style']})")
    keep = {k: v for k, v in sent.items() if k >= today.isoformat()}
    keep.update(current)
    return {"today": today.isoformat(), "days": keep}


def force_send(chat_id, subs, posts, now, subs_state):
    """Кнопка «Мій графік зараз»: шле поточний графік негайно і запам'ятовує це,
    щоб наступна перевірка за розкладом не надіслала те саме вдруге."""
    match = [s for s in subs if s["chat_id"] == chat_id]
    if not match:
        tg("sendMessage", {"chat_id": chat_id, "text": "Спочатку оберіть чергу в меню: /menu"})
        return 0
    sub = match[0]
    key = f"{chat_id}|{sub['queue']}"
    today = now.date()
    wanted = days_for(sub, today)
    sub_state = subs_state.get(key, {})
    schedule, _, current = build(sub["queue"], posts, today, wanted, sub_state)
    if not schedule:
        tg("sendMessage", {"chat_id": chat_id,
                           "text": f"У каналі поки немає графіка для черги {sub['queue']}."})
        return 0
    deliver(sub, schedule, {}, wanted, now, silent=False)
    keep = {k: v for k, v in sub_state.get("days", {}).items() if k >= today.isoformat()}
    keep.update(current)
    record(subs_state, key, {"today": today.isoformat(), "days": keep})
    return 0


def main():
    now = datetime.now(TZ)
    posts = [text for _, text in fetch_posts(CHANNEL)]
    subs = subscribers()

    state = load_state()
    if "days" in state:  # стан зі старої версії (один отримувач) — переносимо
        state = {"subs": {f"{CHAT_ID.strip()}|{QUEUE.strip()}": state}}
    subs_state = state.get("subs", {})

    if FORCE_CHAT:
        try:
            return force_send(FORCE_CHAT, subs, posts, now, subs_state)
        except ChatGone as e:
            print(f"⚠️ {FORCE_CHAT} недоступний: {e}")
            return 0

    failed = False
    for sub in subs:
        key = f"{sub['chat_id']}|{sub['queue']}"
        try:
            new = process(sub, posts, now, subs_state.get(key, {}))
        except ChatGone as e:  # не помилка бота: людина недоступна — не валимо весь запуск
            print(f"⚠️ [{sub['queue']}] {sub['chat_id']} недоступний: {e}")
            if sub.get("src") == "menu":
                report_gone(sub["chat_id"], str(e))
            continue
        except Exception as e:  # помилка одного отримувача не зупиняє інших
            print(f"[{sub['queue']}] помилка для {sub['chat_id']}: {e}")
            failed = True
            continue
        if new:
            record(subs_state, key, new)  # зберігаємо одразу, щоб не задублювати

    # прибираємо стан тих, хто змінив чергу або відписався
    active = {f"{s['chat_id']}|{s['queue']}" for s in subs}
    if WORKER_OK:
        for key in set(subs_state) - active:
            record(subs_state, key, drop=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
