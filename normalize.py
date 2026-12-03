"""Parse brand, size and pack count from crawled product names and compute unit prices.

泡麵以每包（每碗、每杯）單價比價，飲料以每 100 ml／g 單價比價。

Reads output/<platform>/{泡麵,飲料}.csv, keeps every original column, and writes
output/clean/{泡麵,飲料}.csv with extra columns. Original files are not changed.

    python -X utf8 normalize.py               產生清洗後的 CSV
    python -X utf8 normalize.py --check       用範例品名檢查解析規則
    python -X utf8 normalize.py --max-age 48  超過 48 小時的報價記為不可比價
"""
import argparse
import csv
import re
import sys
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

CATEGORIES = ("泡麵", "飲料")
# Platform folders under output/ to read; missing or empty files are skipped.
SOURCES = ("amart_retry", "momo", "pchome", "pxmart_pxbox", "pxmart_pxgo", "rakuten",
           # crawler.py --products results (one folder per platform, or all platforms together)
           "products/amart_retry", "products/momo", "products/pchome", "products/pxmart_pxbox",
           "products/pxmart_pxgo", "products/rakuten", "products")
EXTRA_FIELDS = ("品牌", "單位規格", "規格單位", "入數", "總量", "每100單價", "每包單價", "最小單位", "克數", "分組鍵", "可比價", "不可比原因", "解析狀態")
NOODLE_OPTIONS = (
    ("台酒", r"台酒|台灣菸酒|TTL", {
        "麻油雞麵": r"麻油雞", "花雕酸菜牛肉麵": r"(?:花雕)?酸菜牛肉?",
        "花雕雞麵": r"花雕雞", "三杯雞乾麵": r"三杯雞",
    }),
    ("三養火辣雞", r"三養|SamYang", {
        "經典": r"經典|原味", "奶油白醬": r"奶油白醬", "起司": r"起司",
        "2倍辣": r"2\s*倍辣", "湯麵": r"湯麵", "粉紅醬": r"粉紅醬",
    }),
    ("日清咚兵衛", r"兵衛", {
        "豆皮烏龍": r"(?:豆皮|油豆腐)烏龍", "咖哩烏龍": r"咖哩烏龍",
        "沖繩蕎麥": r"沖繩蕎麥", "天婦羅": r"天婦羅",
        "鴨肉蕎麥": r"鴨肉.*?蕎麥", "蔬菜天婦羅": r"蔬菜天婦羅",
    }),
    ("農心", r"農心|NONG\s*SHIM", {
        "炸王炸醬麵": r"炸王", "辛拉麵": r"辛拉麵", "安城湯麵": r"安城",
        "拌冷麵": r"拌冷麵", "炒碼麵": r"炒碼麵", "馬鈴薯麵": r"馬鈴薯麵",
        "辣白菜": r"辣白菜", "生生": r"生生",
    }),
    ("日清元祖雞", r"元祖雞", {
        "醬油玉米": r"醬油玉米", "泡菜": r"泡菜",
    }),
)
# Categories compared by price per pack (bowl/cup) instead of per 100 ml/g.
PER_PACK_CATEGORIES = {"泡麵"}
# Smallest serving unit of instant noodles. 袋 alone is usually the outer bag ("5包/袋"),
# so it only counts as 包 in words such as 袋麵 / 袋裝.
SERVING_UNITS = {"包": "包", "碗": "碗", "杯": "杯", "桶": "桶", "份": "包"}   # 一份算一包
SERVING_COUNT = re.compile(r"(?<![\d.])\d+\s*(包|碗|杯|桶|份)")   # 85g*4包, 12桶/箱
SERVING_SLASH = re.compile(r"[/／]\s*(包|碗|杯|桶|份)(?!裝)")      # 185g/碗
SERVING_WORDS = (
    ("包", r"袋麵|包麵|袋裝|包裝麵|風味袋|重量包|超值包|單包"
          r"|入\s*[/／]?\s*袋|[x×*Ｘ]\s*\d+\s*袋|\d+\s*袋\s*(?:組|入)|袋\s*\d+\s*入"),   # 5入/袋, x6袋
    ("碗", r"碗麵|碗裝|重量碗|大碗|風味碗|麵碗|紙碗|[(（]碗[)）]"),
    ("杯", r"杯麵|杯裝|風味杯|杯湯"),
    ("桶", r"桶麵|桶裝|風味桶"),
)
# Unit prices outside these ranges are almost always parse or price errors; they are kept but not compared.
PRICE_RANGE = {"泡麵": (5, 150), "飲料": (1, 100)}   # 泡麵：每包；飲料：每 100 ml／g
THREE_FLAVOR_BUNDLE = re.compile(r"(?<!\d)(?:3|三)\s*口味組")
THREE_FLAVOR_PRICE_MAX = 250
# A single instant-noodle pack above this weight is a bag or box total ("超值包5入(600g)").
MAX_PACK_GRAMS = 250
# 供貨 values that count as purchasable.
AVAILABLE = {"有現貨", "庫存有限", "現貨供應", "有庫存", "頁面顯示可購買"}
# Platforms whose leading 【...】 is usually the brand (Rakuten's is often the shop name).
BRACKET_BRAND_SITES = {"momo", "全聯", "全聯小時達"}

# Canonical brand -> names that appear in product titles. Spaces in an alias match any spacing.
BRANDS = {
    "統一": ("統一", "阿Q", "阿Ｑ", "來一客", "滿漢", "茶裏王", "純喫茶", "飲冰室"),
    "維力": ("維力", "一度贊"),
    "味丹": ("味丹", "味味A", "味味Ａ"),
    "農心": ("農心", "辛拉麵"),
    "日清": ("日清", "NISSIN", "合味道"),
    "三養": ("三養",),
    "不倒翁": ("不倒翁",),
    "MIURA": ("MIURA",),
    "MARUTAI": ("MARUTAI",),
    "台酒": ("台酒", "台灣菸酒", "TTL"),
    "金車": ("金車", "伯朗"),
    "黑松": ("黑松",),
    "可口可樂": ("可口可樂", "Coca Cola", "Coca-Cola", "雪碧", "原萃"),
    "立頓": ("立頓", "Lipton"),
    "維他露": ("維他露", "舒跑", "御茶園"),
    "悅氏": ("悅氏",),
    "光泉": ("光泉",),
    "義美": ("義美",),
    "愛之味": ("愛之味",),
    "泰山": ("泰山",),
    "波蜜": ("波蜜",),
    "開喜": ("開喜",),
    "樹頂": ("樹頂", "Tree Top"),
    "寶礦力": ("寶礦力",),
    "可爾必思": ("可爾必思",),
    "保力達": ("保力達",),
    "星巴克": ("星巴克", "STARBUCKS"),
}
ALIASES = sorted(((re.compile(re.escape(alias).replace(r"\ ", r"\s*"), re.I), brand)
                  for brand, names in BRANDS.items() for alias in names),
                 key=lambda pair: -len(pair[0].pattern))

NOISE = (
    r"\s*-\s*momo購物網.*$",            # momo page-title suffix
    r"【愛買】",
    r"[_\s]*[(（]?效期[^)）]*[)）]?",     # expiry notes
)
UNITS = {"ml": ("ml", 1), "毫升": ("ml", 1), "cc": ("ml", 1), "公升": ("ml", 1000), "l": ("ml", 1000),
         "kg": ("g", 1000), "公斤": ("g", 1000), "g": ("g", 1), "公克": ("g", 1), "克": ("g", 1)}
SIZE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(ml|毫升|cc|公升|kg|公斤|公克|克|g|l)(?![a-wyz])", re.I)
INNER = "入|包|碗|杯|桶|人份|份|食|瓶|罐|支"   # one item
OUTER = "盒|袋|組|箱|件"               # a bundle of items
PACK = f"{INNER}|{OUTER}"
COUNT = re.compile(
    rf"共\s*(?P<total>\d+)\s*(?:{INNER})"
    rf"|共\s*(?P<outer_total>\d+)\s*(?:{OUTER})"        # 共2箱 only restates the bundle count
    rf"|[x×*Ｘ＊]\s*(?P<mul>\d+)\s*(?P<mul_unit>{PACK})?"
    rf"|(?P<num>\d+)\s*(?P<num_unit>{PACK})"
    r"|(?P<zh>[一二兩三四五六七八九十]+)(?P<zh_unit>入|組)", re.I)
ZH_DIGITS = {"一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
GROUP_NOISE = (
    r"[|｜].*$",                         # Rakuten promo text after a bar
    r"【[^】]*】", r"『[^』]*』", r"「[^」]*」",
    r"\b[A-Z]\d{5,}\b",                  # shop item codes
    r"[/／\\](?:箱|組|袋|盒|瓶|罐|杯|碗|包|入)",
    r"箱購|整箱|官方直營|口味任選|任選|多款供選|口味多選|免運費?|隔日出貨",
    # Words that differ between platforms for the same product.
    r"系列|口味|組合|超值|箱裝|官方|境內版|即期品|預購|現貨|泡麵|速食麵|團購",
    r"杯麵|碗麵|袋麵|桶麵|包麵|杯裝|碗裝|袋裝|風味杯|風味碗|風味袋|風味桶|風味|味(?!味)",
    r"\d+",
)
# Brand aliases that name a product line (雪碧, 舒跑, 滿漢) rather than the company; they stay in the group key.
LINE_ALIASES = [(pattern, brand) for pattern, brand in ALIASES
                if not pattern.pattern.isascii() and pattern.pattern != re.escape(brand)]


def zh_number(text):
    if text == "十":
        return 10
    if text.startswith("十"):
        return 10 + ZH_DIGITS.get(text[1:], 0)
    if text.endswith("十"):
        return ZH_DIGITS.get(text[:-1], 0) * 10
    if "十" in text:
        tens, ones = text.split("十", 1)
        return ZH_DIGITS.get(tens, 0) * 10 + ZH_DIGITS.get(ones, 0)
    return ZH_DIGITS.get(text, 0)


def clean_name(name):
    for pattern in NOISE:
        name = re.sub(pattern, "", name)
    return name.strip()


def sizes(name):
    """Return the distinct sizes in the name, converted to (amount, unit)."""
    found = []
    for amount, unit in SIZE.findall(name):
        base, factor = UNITS[unit.lower()]
        value = round(float(amount) * factor, 3)
        if (value, base) not in found:
            found.append((value, base))
    return found


def count_terms(name):
    """Return (total, [(value, kind)]) for the pack counts in the name; kind is inner or outer."""
    terms, restated = [], set()
    for match in COUNT.finditer(SIZE.sub(" ", name)):
        if match["total"]:
            return int(match["total"]), terms
        if match["outer_total"]:
            restated.add(int(match["outer_total"]))
            continue
        value = int(match["mul"] or match["num"] or 0) or zh_number(match["zh"] or "")
        unit = match["mul_unit"] or match["num_unit"] or match["zh_unit"] or ""
        kind = "outer" if unit and re.fullmatch(OUTER, unit) else "inner"
        # The same number is often repeated ("5入/袋 … 5入"); count it once per kind, so 2盒(2入/盒) is 4.
        if value > 1 and (value, kind) not in terms:
            terms.append((value, kind))
    # "2箱組 … x 48瓶 (共2箱)": the 48 already covers both boxes.
    return None, [(value, kind) for value, kind in terms if not (kind == "outer" and value in restated)]


def pack_count(name):
    """Multiply the distinct pack counts in the name; a stated total (共N入) wins."""
    total, terms = count_terms(name)
    if total:
        return total
    if not terms:
        return None
    count = 1
    for value, _ in terms:
        count *= value
    return count


def pack_grams(name, grams, unit):
    """Return the weight of one pack when the name gives a bag or box total, or None if unclear."""
    if grams <= MAX_PACK_GRAMS:
        return grams
    _, terms = count_terms(name)
    if unit in ("碗", "杯", "桶") and not any(kind == "inner" for _, kind in terms):
        return grams   # one large bowl, e.g. 滿漢御品 268g
    for value, kind in terms:
        if kind == "inner" and 40 <= grams / value <= MAX_PACK_GRAMS:
            return round(grams / value, 1)
    return None


def brand_of(site, name):
    best = None
    for pattern, brand in ALIASES:
        match = pattern.search(name)
        if match and (best is None or match.start() < best[0]):
            best = (match.start(), brand)
    if best:
        return best[1]
    leading = re.match(r"\s*【([^】]+)】", name)
    return leading[1].strip() if leading and site in BRACKET_BRAND_SITES else ""


def group_key(brand, name):
    """品牌｜產品線｜品名核心. Loose on purpose so the same product matches across platforms."""
    if not brand:
        return ""
    text = unicodedata.normalize("NFKC", name).replace("臺", "台")
    # The product line is read from the whole name, because some platforms put it inside 【】.
    lines = [(match.start(), match[0]) for pattern, alias_brand in LINE_ALIASES if alias_brand == brand
             for match in [pattern.search(text)] if match]
    line = re.sub(r"\s+", "", min(lines)[1]).lower() if lines else ""
    core = SIZE.sub("", text)
    core = COUNT.sub("", core)
    for pattern in GROUP_NOISE:
        core = re.sub(pattern, "", core)
    for pattern, alias_brand in ALIASES:
        if alias_brand == brand:
            core = pattern.sub("", core)
    core = re.sub(r"[\W_]+", "", core).lower()
    if not line and not core:
        core = brand.lower()   # just the brand, e.g. 可口可樂 1250ml
    return "｜".join(part for part in (brand, line, core) if part)


def serving_unit(name):
    """Return 包/碗/杯/桶/份 for an instant-noodle name, or 未知 when absent or contradictory."""
    for pattern in (SERVING_COUNT, SERVING_SLASH):
        found = set(pattern.findall(name))
        if len(found) == 1:
            return SERVING_UNITS[found.pop()]
        if found:
            return "未知"
    found = {unit for unit, words in SERVING_WORDS if re.search(words, name)}
    return found.pop() if len(found) == 1 else "未知"


def number(value):
    return str(int(value)) if float(value).is_integer() else str(round(value, 2))


def parse(site, raw_name):
    """Return the extra columns for one product name (without 可比價)."""
    name = clean_name(raw_name)
    brand = brand_of(site, name)
    found = sizes(name)
    count = pack_count(name)
    result = {"品牌": brand, "單位規格": "", "規格單位": "", "入數": "", "總量": "",
              "分組鍵": group_key(brand, name)}
    if len(found) > 1 or (not found and count is None):
        result["解析狀態"] = "失敗"
        return result
    result["入數"] = str(count or 1)
    if not found:
        result["解析狀態"] = "缺容量"
        return result
    amount, unit = found[0]
    result.update({"單位規格": number(amount), "規格單位": unit,
                   "總量": number(amount * (count or 1)), "解析狀態": "成功"})
    return result


def normalize_row(category, row, max_age, now):
    name = clean_name(row["品名"])
    if category in PER_PACK_CATEGORIES:
        name = unicodedata.normalize("NFKC", name)
        name = re.sub(r"(?<![\d.])([1-9]\d(?:\.\d+)?)\s*([xX×*]\s*[1-9]\d*\s*入)", r"\1g\2", name)
        broth_counts = re.findall(r"湯底\s*[x×*]\s*([1-9]\d*)", name, re.I)
        if len(broth_counts) > 1 and not re.search(r"共\s*\d+\s*入", name):
            name = f"共{sum(map(int, broth_counts))}入 {name}"
        bundle_counts = re.search(r"(\d+)\s*入\s*\+[^+]+?(\d+)\s*入\s*/\s*組", name)
        if bundle_counts and not re.search(r"共\s*\d+\s*入", name):
            bundle_size = sum(map(int, bundle_counts.groups()))
            bundles = re.search(r"([1-9]\d*|[一二兩三四五六七八九十]+)\s*組",
                                name[bundle_counts.end():])
            if bundles:
                amount = bundles[1]
                bundle_size *= int(amount) if amount.isdecimal() else zh_number(amount)
            name = f"共{bundle_size}入 {name}"
    extra = parse(row["平台"], name)
    extra["最小單位"] = extra["克數"] = ""
    bag_weight = multiple_options = False
    if category in PER_PACK_CATEGORIES:
        extra["最小單位"] = serving_unit(name)
        # A bar inside a storefront label is part of the title, not a promotion separator.
        option_name = re.sub(r"【[^】]*】", lambda match: match[0].replace("|", ""), name)
        option_name = option_name.split("|", 1)[0]
        for series, pattern, labels in NOODLE_OPTIONS:
            if not re.search(pattern, option_name, re.I):
                continue
            if series == "三養火辣雞" and not re.search(r"火辣雞|火雞|辣雞", option_name):
                continue
            options = [label for label, alias in labels.items() if re.search(alias, option_name)]
            if "蔬菜天婦羅" in options and not re.search(r"(?<!蔬菜)天婦羅", option_name):
                options.remove("天婦羅")
            multiple_options = len(options) > 1 or bool(re.search(r"袋裝\s*[/／]\s*碗裝|碗裝\s*[/／]\s*袋裝", option_name))
            if options and (multiple_options or series in {"台酒", "三養火辣雞", "日清咚兵衛", "日清元祖雞"}):
                extra["分組鍵"] = f"{series}｜{'／'.join(options)}"
            break
        if not extra["入數"] and re.search(r"單包|(?<!\d)1\s*(?:入|包|碗|杯|桶|人份|份)", option_name):
            extra["入數"] = "1"
        if not extra["入數"] and THREE_FLAVOR_BUNDLE.search(option_name):
            extra["入數"] = "3"
        unspecified_bundle = re.search(r"[\d一二兩三四五六七八九十]+\s*口味組|買\s*\d+\s*送\s*\d+", option_name)
        if not extra["入數"] and not multiple_options and not unspecified_bundle:
            # For a listed assortment such as 52g/51g/52g 各一杯, each size occurrence is one cup.
            cup_count = len(SIZE.findall(option_name)) if "各一杯" in option_name else 0
            extra["入數"] = str(cup_count or pack_count(option_name) or 1)
        if extra["最小單位"] == "未知":
            extra["最小單位"] = "份"
        if extra["規格單位"] == "g":
            grams = pack_grams(name, float(extra["單位規格"]), extra["最小單位"])
            if grams is None:
                bag_weight = True
                extra.update({"單位規格": "", "規格單位": "", "總量": "", "解析狀態": "缺容量"})
            else:
                extra["單位規格"] = number(grams)
                extra["總量"] = number(grams * int(extra["入數"]))
        extra["克數"] = f"{extra['單位規格']}g" if extra["規格單位"] == "g" else "none"
        if extra["分組鍵"]:
            unit = extra["最小單位"]
            comparison_unit = {"杯": "碗／桶／杯", "碗": "碗／桶／杯", "桶": "碗／桶／杯",
                               "包": "包／份", "份": "包／份"}.get(unit, unit)
            extra["分組鍵"] += f"｜{comparison_unit}"
    try:
        price = float(row["售價"].replace(",", ""))
    except ValueError:
        price = None
    try:
        # An original price below the selling price is a crawl error, not a discount.
        if row.get("原價") and float(row["原價"].replace(",", "")) < (price or 0):
            row = {**row, "原價": ""}
    except ValueError:
        pass
    total = float(extra["總量"]) if extra["總量"] else None
    extra["每100單價"] = f"{price / total * 100:.2f}" if price and total else ""
    count = int(extra["入數"]) if extra["入數"] else None
    extra["每包單價"] = f"{price / count:.2f}" if price and count and category in PER_PACK_CATEGORIES else ""
    unit_price = extra["每包單價"] if category in PER_PACK_CATEGORIES else extra["每100單價"]
    fresh = True
    if max_age is not None:
        try:
            sampled = datetime.fromisoformat(row["採樣時間(UTC)"])
            fresh = (now - sampled).total_seconds() <= max_age * 3600
        except ValueError:
            fresh = False
    low, high = PRICE_RANGE.get(category, (0, float("inf")))
    if category in PER_PACK_CATEGORIES and count == 3 and THREE_FLAVOR_BUNDLE.search(option_name):
        high = THREE_FLAVOR_PRICE_MAX
    if row["供貨"] not in AVAILABLE:
        reason = "缺貨"
    elif bag_weight:
        reason = "克數為整袋"
    elif multiple_options:
        reason = "多款共用報價"
    elif not unit_price:
        reason = "無單價"
    elif not low <= float(unit_price) <= high:
        reason = "單價異常"
    elif not fresh:
        reason = "報價過期"
    else:
        reason = ""
    extra["可比價"] = "否" if reason else "是"
    extra["不可比原因"] = reason
    return {**row, **extra}


def sampled_at(row):
    """Sample time as an aware datetime; unreadable times sort oldest."""
    try:
        value = datetime.fromisoformat(row.get("採樣時間(UTC)", ""))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def run(source, out, max_age):
    out.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    for category in CATEGORIES:
        rows = []
        for folder in SOURCES:
            path = source / folder / f"{category}.csv"
            if path.exists():
                with path.open(encoding="utf-8-sig", newline="") as handle:
                    rows.extend(csv.DictReader(handle))
        if not rows:
            print(f"[{category}] 沒有資料，略過。")
            continue
        # The same product can come from both the default crawl and the product list; keep the newest sample.
        unique = {}
        for row in rows:
            key = (row["平台"], row["網址"])
            if key not in unique or sampled_at(row) > sampled_at(unique[key]):
                unique[key] = row
        if len(unique) < len(rows):
            print(f"[{category}] 合併重複商品 {len(rows) - len(unique)} 筆（同平台、同網址）。")
        rows = list(unique.values())
        cleaned = [normalize_row(category, row, max_age, now) for row in rows]
        target = out / f"{category}.csv"
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=[*rows[0].keys(), *EXTRA_FIELDS])
            writer.writeheader()
            writer.writerows(cleaned)
        print(f"[{category}] 寫入 {len(cleaned)} 筆 → {target}")
        stats = Counter((row["平台"], row["解析狀態"]) for row in cleaned)
        usable = Counter(row["平台"] for row in cleaned if row["可比價"] == "是")
        for site in dict.fromkeys(row["平台"] for row in cleaned):
            total = sum(n for (s, _), n in stats.items() if s == site)
            print(f"    {site}: 共 {total}，成功 {stats[(site, '成功')]}，缺容量 {stats[(site, '缺容量')]}，"
                  f"失敗 {stats[(site, '失敗')]}，可比價 {usable[site]}")
        groups = Counter(row["分組鍵"] for row in cleaned if row["分組鍵"] and row["可比價"] == "是")
        multi = sum(1 for key in groups if len({(r["單位規格"], r["入數"]) for r in cleaned
                                               if r["分組鍵"] == key and r["可比價"] == "是"}) > 1)
        print(f"    可比價的分組 {len(groups)} 個，其中 {multi} 個有兩種以上規格")
        if category in PER_PACK_CATEGORIES:
            units = Counter(row["最小單位"] for row in cleaned)
            print("    最小單位：" + "，".join(f"{unit} {n}" for unit, n in units.most_common())
                  + "（未辨識包裝歸為份）")
        reasons = Counter(row["不可比原因"] for row in cleaned if row["不可比原因"])
        print("    不可比原因：" + ("，".join(f"{r} {n}" for r, n in reasons.most_common()) or "無"))


# (平台, 品名, 品牌, 單位規格, 規格單位, 入數, 解析狀態)
EXAMPLES = (
    ("愛買", "味丹 味味A排骨雞麵(90G/5入)【愛買】", "味丹", "90", "g", "5", "成功"),
    ("momo", "【味丹】皇朝牛筋麵 2碗/組 185g/碗(泡麵) - momo購物網 - 好評推薦 -2026年12月", "味丹", "185", "g", "2", "成功"),
    ("全聯", "【味味A】肉骨茶湯麵(85gx5入)x6組_效期2027/2/8", "味丹", "85", "g", "30", "成功"),
    ("樂天", "不倒翁Q拉麵 110公克 X 40包", "不倒翁", "110", "g", "40", "成功"),
    ("愛買", "統一麵碗麵系列(鮮蝦/肉燥/蔥燒牛肉/肉骨茶)(3碗/組)【愛買】", "統一", "", "", "3", "缺容量"),
    ("愛買", "維力酸辣蝦風味杯麵58g【兩入組】【愛買】", "維力", "58", "g", "2", "成功"),
    ("momo", "【NISSIN 日清】合味道原味系列杯麵 18入組杯麵 口味任選(海鮮味/鮮蝦味 70g/杯x18杯組) - momo購物網 - 好評推薦 -2026年12月",
     "日清", "70", "g", "18", "成功"),
    ("momo", "【金車/伯朗】奧利多碳酸飲料240mlx2箱(共48入) - momo購物網 - 好評推薦 -2026年12月", "金車", "240", "ml", "48", "成功"),
    ("PChome", "Juver 蘋果汁(200毫升X30入/箱)", "", "200", "ml", "30", "成功"),
    ("愛買", "悅氏健茶到油切綠茶2L【愛買】", "悅氏", "2000", "ml", "1", "成功"),
    ("PChome", "Tree top 樹頂 100%純蘋果汁 2Lx1入", "樹頂", "2000", "ml", "1", "成功"),
    ("愛買", "立頓琥珀紅茶 300mlx24入/箱【愛買】", "立頓", "300", "ml", "24", "成功"),
    ("momo", "【STARBUCKS 星巴克】110元星享飲料券 - momo購物網 - 好評推薦 -2026年12月", "星巴克", "", "", "", "失敗"),
    ("PChome", "Nissin 日清 合味道杯麵(口味多選/杯)", "日清", "", "", "", "失敗"),
    ("momo", "【熱浪島】熱浪叻沙湯麵 (3份/包) 泡麵 南洋 全素", "熱浪島", "", "", "3", "缺容量"),
    ("樂天", "風神拌麵 古早味蔥香雞汁 118g(1人份)×3包", "", "118", "g", "3", "成功"),
    ("全聯", "【藍海饌】得獎牛肉麵多口味任選*2盒(2入/盒 牛肉麵 牛肉湯 團購美食)", "藍海饌", "", "", "4", "缺容量"),
    ("樂天", "維大力汽水 330ml x 48瓶 (共2箱) 汽水 (HS嚴選)", "", "330", "ml", "48", "成功"),
    ("愛買", "維力迷你麵野菜拉麵20g*4【兩入組】【愛買】", "維力", "20", "g", "8", "成功"),
    ("樂天", "2箱組 勝獅蘇打汽水 325ml x 48瓶 (共2箱) 免運費 氣泡水 泰國進口 (HS嚴選)", "", "325", "ml", "48", "成功"),
    ("PChome", "Nissin 日清 拉王袋麵 醬油風味 3食入 (273g)", "日清", "273", "g", "3", "成功"),
)
# (品名, 最小單位)
SERVING_EXAMPLES = (
    ("維力大炒一番袋麵系列(鐵板牛肉/九層塔蛤蜊)(85g*4包)【愛買】", "包"),
    ("農心辛拉麵韓式粉紅醬(5入/袋)【愛買】", "包"),
    ("【味味A】排骨雞風味乾麵(123gx4入)x6袋_效期2027/2/5", "包"),
    ("【NONG SHIM 農心】農心 辛拉麵超值包5入(600g)", "包"),
    ("統一來一客杯麵系列(牛肉蔬菜/鮮蝦魚板)(3碗/組)【愛買】", "碗"),
    ("【統一麵】風味碗12入/箱(肉燥特大/蔥燒牛肉/鮮蝦/肉骨茶)", "碗"),
    ("【來一客】風味杯x12入/箱(鮮蝦魚板/牛肉蔬菜)", "杯"),
    ("台酒麵攤袋麵系列(三杯雞乾麵/酒燉排骨湯麵)(5入/袋)【愛買】", "包"),
    ("【味丹】双響泡－沙茶鍋燒湯麵 12桶/箱 113g/碗(泡麵)", "桶"),
    ("【熱浪島】熱浪叻沙湯麵 (3份/包) 泡麵 南洋 全素", "包"),
    ("iFit 推薦 微卡蒟蒻湯麵(188gx3份入)", "包"),
    ("【台酒TTL】台酒花雕酸菜牛肉麵-袋裝/碗裝 泡麵 速食麵", "未知"),
    ("維力炸醬麵-原味 90gx5入", "未知"),
)


def check():
    failures = 0
    for site, name, *expected in EXAMPLES:
        got = parse(site, name)
        actual = [got["品牌"], got["單位規格"], got["規格單位"], got["入數"], got["解析狀態"]]
        if actual != expected:
            failures += 1
            print(f"✗ {name}\n    預期 {expected}\n    實際 {actual}")
    for name, expected in SERVING_EXAMPLES:
        actual = serving_unit(name)
        if actual != expected:
            failures += 1
            print(f"✗ {name}\n    預期最小單位 {expected}\n    實際 {actual}")
    total = len(EXAMPLES) + len(SERVING_EXAMPLES)
    print(f"{total - failures}/{total} 個範例通過。")
    return 1 if failures else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="從品名解析品牌、容量、入數，計算單價（泡麵每包、飲料每 100 ml／g）。")
    parser.add_argument("--src", type=Path, default=Path("output"), help="原始 CSV 所在目錄，預設 output")
    parser.add_argument("--out", type=Path, default=Path("output/clean"), help="輸出目錄，預設 output/clean")
    parser.add_argument("--max-age", type=float, help="超過這個小時數的報價記為不可比價，預設不檢查")
    parser.add_argument("--check", action="store_true", help="只用範例品名檢查解析規則")
    args = parser.parse_args(argv)
    if args.check:
        return check()
    run(args.src, args.out, args.max_age)
    return 0


if __name__ == "__main__":
    sys.exit(main())
