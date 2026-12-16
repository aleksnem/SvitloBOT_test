"""Зливає зміни цього запуску (state_update.json) з найсвіжішим state.json з репозиторію."""
import json
import os

base = os.path.dirname(os.path.abspath(__file__))
state_path = os.path.join(base, "state.json")
update_path = os.path.join(base, "state_update.json")

try:
    with open(state_path, encoding="utf-8") as f:
        state = json.load(f)
except (FileNotFoundError, json.JSONDecodeError):
    state = {}
if "days" in state:  # дуже старий формат (один отримувач) — його перенесе bot.py
    state = {"subs": {}}
subs = state.setdefault("subs", {})

with open(update_path, encoding="utf-8") as f:
    upd = json.load(f)
for key in upd.get("drop", []):
    subs.pop(key, None)
subs.update(upd.get("set", {}))

with open(state_path, "w", encoding="utf-8") as f:
    json.dump(state, f, ensure_ascii=False, indent=2)
print(f"state: +{len(upd.get('set', {}))} −{len(upd.get('drop', []))}")
