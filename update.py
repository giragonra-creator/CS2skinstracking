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

items = {n: o for n, o in prices.items() if n and (WEAR.search(n) or n.startswith("★"))}
if not items:
    raise SystemExit("Нет данных, старая версия сайта остаётся")

API = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/"
en = attempt("каталог en", lambda: get(API + "en/skins.json"), [])
ru = {s["id"]: s for s in attempt("каталог ru", lambda: get(API + "ru/skins.json"), [])}
meta = {}
for s in en:
    r = ru.get(s["id"], s)
    pair = lambda key: [(r.get(key) or {}).get("name", ""), (s.get(key) or {}).get("name", "")]
    meta[s["name"]] = {"n": r.get("name", ""), "i": s.get("image", ""), "c": pair("category"), "w": pair("weapon"),
                       "r": pair("rarity"), "k": (s.get("rarity") or {}).get("color", ""),
                       "f": [s.get("min_float"), s.get("max_float")]}
print("Скинов в каталоге:", len(meta))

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
with open("site/data.json", "w", encoding="utf-8") as f:
    json.dump({"updated": datetime.now(timezone.utc).isoformat(), "rub": rub, "top": top, "real": real,
               "meta": {k: meta[k] for k in {base(n) for n in items} if k in meta},
               "items": [[n, o, links.get(n, {})] for n, o in sorted(items.items())]},
              f, ensure_ascii=False, separators=(",", ":"))
print("Предметов:", len(items), "Популярных:", len(top))
