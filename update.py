"""Собирает бесплатные прайс-листы площадок и создаёт папку site/ для GitHub Pages."""
import json, os, shutil, urllib.request
from datetime import datetime, timezone

CATALOG = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/ru/skins_not_grouped.json"

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 skin-price-bot"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)

def rows(data):
    return data.get("items", []) if isinstance(data, dict) else data

# каждая функция отдаёт пары (market_hash_name, цена в долларах)
def skinport():
    import brotli  # Skinport отдаёт данные только в сжатии brotli
    req = urllib.request.Request("https://api.skinport.com/v1/items?app_id=730&currency=USD",
                                 headers={"User-Agent": "Mozilla/5.0 skin-price-bot", "Accept-Encoding": "br"})
    with urllib.request.urlopen(req, timeout=120) as r:
        for item in json.loads(brotli.decompress(r.read())):
            yield item.get("market_hash_name"), item.get("min_price")

def lisskins():
    for r in rows(get("https://lis-skins.com/market_export_json/csgo.json")):
        yield r.get("name") or r.get("market_hash_name"), r.get("unlocked_price") or r.get("price")

def marketcsgo():
    for r in rows(get("https://market.csgo.com/api/v2/prices/USD.json")):
        yield r.get("market_hash_name"), r.get("price")

def waxpeer():
    for r in rows(get("https://api.waxpeer.com/v1/prices?game=csgo")):
        steam = r.get("steam_price")  # ориентир цены Steam из данных Waxpeer
        if isinstance(steam, (int, float)) and steam > 0:
            prices.setdefault(r.get("name"), {})["steam"] = steam / 1000
        yield r.get("name"), (r.get("min") or 0) / 1000  # цена в тысячных доллара

def whitemarket():
    for r in rows(get("https://export.white.market/v1/prices/730.json")):
        yield r.get("market_hash_name") or r.get("name"), r.get("price")

prices = {}
for source in (lisskins, marketcsgo, waxpeer, whitemarket, skinport):
    key, count = source.__name__, 0
    try:
        for name, price in source():
            price = float(price or 0)
            if name and price > 0:
                offers = prices.setdefault(name, {})
                offers[key] = min(price, offers.get(key, price))
                count += 1
        print(f"{key}: {count} цен")
    except Exception as e:  # одна упавшая площадка не ломает остальные
        print(f"{key}: ОШИБКА {e}")

items = [[s.get("name", ""), s["market_hash_name"], prices[s["market_hash_name"]]]
         for s in get(CATALOG) if s.get("market_hash_name") in prices]
if not items:
    raise SystemExit("Нет данных, старая версия сайта остаётся")

os.makedirs("site", exist_ok=True)
shutil.copy("index.html", "site/index.html")
with open("site/data.json", "w", encoding="utf-8") as f:
    json.dump({"updated": datetime.now(timezone.utc).isoformat(), "items": items},
              f, ensure_ascii=False, separators=(",", ":"))
print("Скинов:", len(items))
