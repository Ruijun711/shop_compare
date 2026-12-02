"""Parse brand, size and pack count from crawled product names and compute unit prices.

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
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

CATEGORIES = ("泡麵", "飲料")
# Platform folders under output/ to read; missing or empty files are skipped.
SOURCES = ("amart_retry", "momo", "pchome", "pxmart_pxbox", "pxmart_pxgo", "rakuten")
EXTRA_FIELDS = ("品牌", "單位規格", "規格單位", "入數", "總量", "每100單價", "分組鍵", "可比價", "解析狀態")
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
    "台酒": ("台酒",),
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
PACK = r"入|包|碗|杯|瓶|罐|盒|袋|組|箱|件"
COUNT = re.compile(
    rf"共\s*(?P<total>\d+)\s*(?:{PACK})"
    rf"|[x×*Ｘ＊]\s*(?P<mul>\d+)\s*(?:{PACK})?"
    rf"|(?P<num>\d+)\s*(?:{PACK})"
    r"|(?P<zh>[一二兩三四五六七八九十]+)(?=入|組)", re.I)
ZH_DIGITS = {"一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
GROUP_NOISE = (
    r"[|｜].*$",                         # Rakuten promo text after a bar
    r"【[^】]*】", r"『[^』]*』", r"「[^」]*」",
    r"\b[A-Z]\d{5,}\b",                  # shop item codes
    r"[/／\\](?:箱|組|袋|盒|瓶|罐|杯|碗|包|入)",
    r"箱購|整箱|官方直營|口味任選|任選|多款供選|口味多選|免運費?|隔日出貨",
)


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


def pack_count(name):
    """Multiply the distinct pack counts in the name; a stated total (共N入) wins."""
    numbers = []
    for match in COUNT.finditer(SIZE.sub(" ", name)):
        if match["total"]:
            return int(match["total"])
        value = int(match["mul"] or match["num"] or 0) or zh_number(match["zh"] or "")
        if value > 1 and value not in numbers:
            numbers.append(value)
    if not numbers:
        return None
    count = 1
    for value in numbers:
        count *= value
    return count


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
    if not brand:
        return ""
    core = name
    for pattern in GROUP_NOISE:
        core = re.sub(pattern, "", core)
    core = SIZE.sub("", core)
    core = COUNT.sub("", core)
    for pattern, alias_brand in ALIASES:
        if alias_brand == brand:
            core = pattern.sub("", core)
    core = re.sub(r"[\W_]+", "", core).lower()
    return f"{brand}｜{core}" if core else ""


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


def normalize_row(row, max_age, now):
    extra = parse(row["平台"], row["品名"])
    try:
        price = float(row["售價"].replace(",", ""))
    except ValueError:
        price = None
    total = float(extra["總量"]) if extra["總量"] else None
    extra["每100單價"] = f"{price / total * 100:.2f}" if price and total else ""
    fresh = True
    if max_age is not None:
        try:
            sampled = datetime.fromisoformat(row["採樣時間(UTC)"])
            fresh = (now - sampled).total_seconds() <= max_age * 3600
        except ValueError:
            fresh = False
    comparable = row["供貨"] in AVAILABLE and extra["每100單價"] and fresh
    extra["可比價"] = "是" if comparable else "否"
    return {**row, **extra}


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
        cleaned = [normalize_row(row, max_age, now) for row in rows]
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
)


def check():
    failures = 0
    for site, name, *expected in EXAMPLES:
        got = parse(site, name)
        actual = [got["品牌"], got["單位規格"], got["規格單位"], got["入數"], got["解析狀態"]]
        if actual != expected:
            failures += 1
            print(f"✗ {name}\n    預期 {expected}\n    實際 {actual}")
    print(f"{len(EXAMPLES) - failures}/{len(EXAMPLES)} 個範例通過。")
    return 1 if failures else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="從品名解析品牌、容量、入數，計算每 100 ml／g 單價。")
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
