"""Build a local SQLite database from normalize.py output.

    python -X utf8 normalize.py
    python -X utf8 build_db.py            寫入 output/泡麵.sqlite、output/飲料.sqlite

Each category gets its own database with its applicable unit price, rebuilt from scratch on every run. It is a local working copy,
not the shared project schema (db.py).
"""
import argparse
import csv
import os
import sqlite3
import sys
from pathlib import Path

CATEGORIES = ("泡麵", "飲料")
UNIT_PRICE_COLUMNS = {"泡麵": "price_per_pack", "飲料": "price_per_100"}
UNIT_PRICE_FIELDS = {"price_per_pack": "每包單價", "price_per_100": "每100單價"}

SCHEMA = """
CREATE TABLE offers (
    category       TEXT NOT NULL,
    platform       TEXT NOT NULL,
    item_id        TEXT,
    name           TEXT NOT NULL,
    price          REAL,
    original_price REAL,
    availability   TEXT,
    shipping       TEXT,
    sampled_at     TEXT,
    url            TEXT NOT NULL,
    image          TEXT,
    brand          TEXT,
    unit_size      REAL,
    unit           TEXT CHECK (unit IN ('g', 'ml')),
    pack_count     REAL,
    total_size     REAL,
    {unit_price}   REAL,
{noodle_definitions}
    group_key      TEXT,
    comparable     INTEGER NOT NULL CHECK (comparable IN (0, 1)),
    reason         TEXT,
    parse_status   TEXT NOT NULL,
    PRIMARY KEY (platform, url)
);
CREATE INDEX offers_group ON offers (group_key);

-- Cheapest comparable offer for each spec (unit size x pack count) of each group,
-- ordered within the group by price per pack (泡麵) or per 100 ml/g (飲料).
CREATE VIEW variant_comparison AS
WITH ranked AS (
    SELECT *,
           ROW_NUMBER() OVER (
               PARTITION BY group_key, unit, unit_size, pack_count
               ORDER BY price, platform
           ) AS spec_rank
    FROM offers
    WHERE comparable = 1 AND group_key IS NOT NULL
)
SELECT category, group_key, brand, {noodle_projection}unit, unit_size, pack_count, total_size,
       price AS lowest_price, {unit_price}, platform, name, url, sampled_at,
       COUNT(*) OVER (PARTITION BY group_key) AS variant_count
FROM ranked
WHERE spec_rank = 1
ORDER BY group_key, {unit_price};
"""

COLUMNS = {
    "category": "品項", "platform": "平台", "item_id": "商品編號", "name": "品名",
    "price": "售價", "original_price": "原價", "availability": "供貨", "shipping": "運費說明",
    "sampled_at": "採樣時間(UTC)", "url": "網址", "image": "商品圖片", "brand": "品牌",
    "unit_size": "單位規格", "unit": "規格單位", "pack_count": "入數", "total_size": "總量",
    "group_key": "分組鍵", "comparable": "可比價", "reason": "不可比原因", "parse_status": "解析狀態",
}
NUMERIC = {"price", "original_price", "unit_size", "pack_count", "total_size", "price_per_100", "price_per_pack"}


def value(column, raw):
    raw = (raw or "").strip()
    if column == "comparable":
        return 1 if raw == "是" else 0
    if not raw:
        return None
    if column in NUMERIC:
        try:
            return float(raw.replace(",", ""))
        except ValueError:
            return None
    return raw


def build(path, target, category):
    """Load one category's cleaned CSV into a fresh database at target."""
    temp = target.with_suffix(".tmp")
    temp.unlink(missing_ok=True)
    connection = sqlite3.connect(temp)
    inserted = duplicates = 0
    try:
        unit_price = UNIT_PRICE_COLUMNS[category]
        columns = {**COLUMNS, unit_price: UNIT_PRICE_FIELDS[unit_price]}
        noodle_columns = {"serving_unit": "最小單位", "grams": "克數"} if category == "泡麵" else {}
        columns.update(noodle_columns)
        connection.executescript(SCHEMA.format(
            unit_price=unit_price,
            noodle_definitions="\n".join(f"    {column} TEXT," for column in noodle_columns),
            noodle_projection="".join(f"{column}, " for column in noodle_columns),
        ))
        placeholders = ", ".join("?" for _ in columns)
        sql = f"INSERT OR IGNORE INTO offers ({', '.join(columns)}) VALUES ({placeholders})"
        with path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                cursor = connection.execute(
                    sql, [value(column, row.get(field)) for column, field in columns.items()])
                if cursor.rowcount:
                    inserted += 1
                else:
                    duplicates += 1
        connection.commit()
        groups = connection.execute(
            "SELECT COUNT(DISTINCT group_key) FROM variant_comparison WHERE variant_count > 1").fetchone()[0]
    finally:
        connection.close()
    try:
        os.replace(temp, target)
    except PermissionError:
        print(f"無法取代 {target}，請先關閉正在開啟它的程式。新資料留在 {temp}。")
        return 1
    print(f"寫入 {inserted} 筆報價 → {target}")
    if duplicates:
        print(f"略過 {duplicates} 筆重複（同平台、同網址）。")
    print(f"有兩種以上規格可比較的分組：{groups} 個（檢視表 variant_comparison）")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="把 normalize.py 的輸出寫入本機 SQLite。")
    parser.add_argument("--src", type=Path, default=Path("output/clean"), help="清洗後 CSV 的目錄，預設 output/clean")
    parser.add_argument("--out", type=Path, default=Path("output"), help="資料庫輸出目錄，預設 output")
    args = parser.parse_args(argv)
    sources = [(args.src / f"{c}.csv", args.out / f"{c}.sqlite") for c in CATEGORIES]
    if not any(path.exists() for path, _ in sources):
        print(f"{args.src} 裡沒有清洗後的 CSV，請先執行 normalize.py。")
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    status = 0
    for path, target in sources:
        if not path.exists():
            print(f"找不到 {path}，略過。")
            continue
        status = build(path, target, path.stem) or status
    return status


if __name__ == "__main__":
    sys.exit(main())
