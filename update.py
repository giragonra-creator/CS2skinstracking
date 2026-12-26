"""Собирает цены, каталог скинов и популярные предметы в папку site/."""
import json, os, re, shutil, urllib.request
from datetime import datetime, timezone

def get(url, br=False):
    headers = {"User-Agent": "Mozilla/5.0 skin-price-bot"}
    if br:
        headers["Accept-Encoding"] = "br"  # Skinport отвечает только в brotli
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as r:
        raw = r.read()
    if br:
        import brotli
        raw = brotli.decompress(raw)
    return json.loads(raw)

def rows(data):
    return data.get("items", []) if isinstance(data, dict) else data

# источники отдают: название, цена в $, ссылка на скин (если есть в прайс-листе)
def lisskins():
    for r in rows(get("https://lis-skins.com/market_export_json/csgo.json")):
        yield r.get("name"), r.get("unlocked_price") or r.get("price"), r.get("url")

def marketcsgo():
    for r in rows(get("https://market.csgo.com/api/v2/prices/USD.json")):
        yield r.get("market_hash_name"), r.get("price"), None

def waxpeer():
    for r in rows(get("https://api.waxpeer.com/v1/prices?game=csgo")):
        steam = r.get("steam_price")
        if isinstance(steam, (int, float)) and steam > 0:
            prices.setdefault(r.get("name"), {})["steam"] = steam / 1000
        yield r.get("name"), (r.get("min") or 0) / 1000, None

def whitemarket():
    for r in rows(get("https://export.white.market/v1/prices/730.json")):
        yield r.get("market_hash_name"), r.get("price"), r.get("market_product_link")

def skinport():
    for r in get("https://api.skinport.com/v1/items?app_id=730&currency=USD", br=True):
        yield r.get("market_hash_name"), r.get("min_price"), r.get("item_page")

def attempt(title, func, default):
    try:
        return func()
    except Exception as e:  # одна ошибка не ломает весь сайт
        print(f"{title}: ОШИБКА {e}")
        return default

prices, links = {}, {}

def load(source):
    key, count, linked = source.__name__, 0, 0
    for name, price, link in source():
        price = float(price or 0)
        if not name or price <= 0:
            continue
        offers = prices.setdefault(name, {})
        if price <= offers.get(key, price):
            offers[key] = price
            if link:
                links.setdefault(name, {})[key] = link
        count += 1
        linked += bool(link)
    print(f"{key}: {count} цен, прямых ссылок: {linked}")

for source in (lisskins, marketcsgo, waxpeer, whitemarket, skinport):
    attempt(source.__name__, lambda: load(source), None)

WEAR = re.compile(r" \((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)$")
def base(name):
    return WEAR.sub("", name).replace("StatTrak™ ", "").replace("Souvenir ", "")

API = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/"
PAGES = "https://bymykel.github.io/CSGO-API/api/"
NAMES = "https://raw.githubusercontent.com/skingrabbers/csgo-api/generated/names/"

def catalog(lang, file):
    for path in (f"catalog/{lang}/{file}.json", f"catalog/api/{lang}/{file}.json", f"catalog/public/api/{lang}/{file}.json"):
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                if data:
                    print(f"{lang}/{file}: из артефакта {path}")
                    return data
            except Exception as e:
                print(f"{lang}/{file}: битый файл {path} ({e})")
    for base in (API, PAGES):
        data = attempt(f"{lang}/{file}", lambda: get(f"{base}{lang}/{file}.json"), [])
        if data:
            print(f"{lang}/{file}: из сети {base}")
            return data
    return []

NAME_MAPS = {}
def name_map(lang):
    if lang not in NAME_MAPS:
        data = attempt(f"names/{lang}", lambda: get(f"{NAMES}{lang}.json"), {})
        NAME_MAPS[lang] = data if isinstance(data, dict) else {}
    return NAME_MAPS[lang]

# файл каталога -> раздел (по-русски, по-английски)
SECTIONS = {"skins": None, "crates": ("Контейнеры", "Containers"), "agents": ("Агенты", "Agents"),
            "music_kits": ("Наборы музыки", "Music kits"), "stickers": ("Наклейки", "Stickers"),
            "sticker_slabs": ("Наклейки в капсуле", "Sticker slabs"), "keychains": ("Брелоки", "Charms"),
            "highlights": ("Сувенирные брелоки", "Souvenir charms"), "patches": ("Нашивки", "Patches"),
            "graffiti": ("Граффити", "Graffiti"), "collectibles": ("Значки", "Pins"), "keys": ("Ключи", "Keys")}

def crate_section(name):
    for word, pair in (("Terminal", ("Терминалы", "Terminals")), ("Case", ("Кейсы", "Cases")),
                       ("Capsule", ("Капсулы", "Capsules")), ("Package", ("Сувенирные наборы", "Souvenir packages"))):
        if word in name:
            return pair

meta, ru_count = {}, 0
for file, section in SECTIONS.items():
    ru = {s["id"]: s for s in catalog("ru", file)}
    if not ru:  # русского каталога нет — берём готовую карту имён
        nm = name_map("ru")
        if nm:
            ru = {k: {"id": k, "name": v} for k, v in nm.items()}
            print(f"ru/{file}: каталог пуст, подставил карту имён ({len(nm)})")
    ru_count += len(ru)
    for s in catalog("en", file):
        r = ru.get(s["id"], s)
        key = s.get("name") if file == "skins" else s.get("market_hash_name")
        if not key:
            continue
        pair = lambda k: [(r.get(k) or {}).get("name", ""), (s.get(k) or {}).get("name", "")]
        entry = {"n": r.get("name", ""), "i": s.get("image", ""), "r": pair("rarity"),
                 "k": (s.get("rarity") or {}).get("color", "")}
        if file == "skins":
            entry.update(c=pair("category"), w=pair("weapon"), f=[s.get("min_float"), s.get("max_float")])
        else:
            entry["c"] = list((file == "crates" and crate_section(key)) or section)
        meta[key] = entry
print("Позиций в каталоге:", len(meta), "русских:", ru_count)
cyr = re.compile("[А-Яа-яЁё]")
ru_named = sum(1 for v in meta.values() if cyr.search(v.get("n") or ""))
print(f"Названий с кириллицей: {ru_named} из {len(meta)}")
if meta and ru_named < len(meta) * 0.3:
    print("ВНИМАНИЕ: русские названия почти не загрузились — на сайте будет английский. "
          "Проверь задачу catalog и доступность API.")

def base(name):
    name = WEAR.sub("", name)
    return name if name in meta else re.sub(r"^(★ )?(StatTrak™ |Souvenir )", r"\1", name)
WEAR = re.compile(r" \((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)$")

items, other = {}, {}
for name, offers in prices.items():
    if not name:
        continue
    key = base(name)
    if key not in meta and name.startswith("Sealed Graffiti"):  # цвет граффити в скобках
        parent = re.sub(r" \(([^)]*)\)$", "", name)
        if parent in meta:
            meta[name] = {**meta[parent], "n": meta[parent]["n"] + name[len(parent):]}
            key = name
    if WEAR.search(name) or name.startswith("★") or "w" in meta.get(key, {}):
        items[name] = offers
    elif key in meta:
        other[name] = offers
if not items:
    raise SystemExit("Нет данных, старая версия сайта остаётся")

# самые продаваемые за 7 дней (данные Skinport)
history = attempt("продажи", lambda: get("https://api.skinport.com/v1/sales/history?app_id=730&currency=USD", br=True), [])
volume = {h["market_hash_name"]: (h.get("last_7_days") or {}).get("volume") or 0 for h in history}
top, seen = [], set()
for name in sorted(volume, key=volume.get, reverse=True):
    if name in items and base(name) not in seen and max(items[name].values()) >= 3:
        top.append(name)
        seen.add(base(name))
    if len(top) == 12:
        break
real = bool(top)
if not real:
    for skin in ("AK-47 | Redline", "AWP | Asiimov", "AK-47 | Slate", "M4A1-S | Printstream",
                 "AWP | Neo-Noir", "USP-S | Kill Confirmed", "Desert Eagle | Printstream", "AK-47 | Asiimov"):
        name = skin + " (Field-Tested)"
        if name in items:
            top.append(name)

rub = attempt("курс", lambda: get("https://open.er-api.com/v6/latest/USD")["rates"]["RUB"], None)

os.makedirs("site", exist_ok=True)
shutil.copy("index.html", "site/index.html")
def dump(file, part, extra):
    with open("site/" + file, "w", encoding="utf-8") as f:
        json.dump({**extra, "meta": {k: meta[k] for k in {base(n) for n in part} if k in meta},
                   "items": [[n, o, links.get(n, {})] for n, o in sorted(part.items())]},
                  f, ensure_ascii=False, separators=(",", ":"))
dump("data.json", items, {"updated": datetime.now(timezone.utc).isoformat(), "rub": rub, "top": top, "real": real})
dump("other.json", other, {})
print("Скинов:", len(items), "прочих предметов:", len(other))

# уведомления о цене
api, key, bot = (os.getenv(v, "").strip() for v in ("API_URL", "CRON_KEY", "BOT_TOKEN"))

def post(url, body=None, headers={}):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                 headers={"User-Agent": "skin-price-bot", "Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)

def notify(user):
    for name, target in user["alerts"]:
        offers = {k: v for k, v in prices.get(name, {}).items() if k != "steam"}
        if not offers:
            continue
        market = min(offers, key=offers.get)
        cost = round(offers[market] * rub)
        if cost > target:
            continue
        skin = meta.get(base(name), {}).get("n") if user.get("lang") == "ru" else None
        wear = WEAR.search(name)
        title = f"{skin or name}" + (f" ({wear[1]})" if skin and wear else "")
        text = (f"🔔 {title}\nСейчас {cost} ₽ на {market} (ваша цель {target} ₽)" if user.get("lang") == "ru"
                else f"🔔 {name}\nNow {cost} RUB on {market} (your target {target} RUB)")
        post(f"https://api.telegram.org/bot{bot}/sendMessage", {"chat_id": user["id"], "text": text})
        post(api + "/fired", {"id": user["id"], "name": name, "target": target}, {"x-key": key})

if api and key and bot and rub:
    api = api.rstrip("/")
    for user in attempt("уведомления", lambda: post(api + "/alerts", headers={"x-key": key}), []):
        attempt("отправка", lambda: notify(user), None)
