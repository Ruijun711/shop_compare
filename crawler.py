"""Collect public product pages with Selenium and write two UTF-8 CSV files."""
import argparse
import csv
import html
import json
import logging
import re
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

from platforms import amart, carrefour, momo, pchome, pxgo, pxmart, rakuten

FIELDS = ("品項", "平台", "商品編號", "品名", "售價", "原價", "供貨",
          "運費說明", "採樣時間(UTC)", "網址", "商品圖片")
TERMS = {
    "泡麵": ("泡麵", "杯麵", "碗麵", "袋麵", "包麵", "辛拉麵"),
    "飲料": ("飲料", "汽水", "果汁", "奶茶", "茶飲", "運動飲料", "氣泡水", "咖啡飲料"),
}

SITES = {site.NAME: site for site in (pxmart, pxgo, amart, momo, carrefour, pchome, rakuten)}
MATCH = {
    "泡麵": r"泡麵|即食麵|速食麵|杯[麵面]|桶麵|袋麵|包麵|碗麵|拉麵|炸醬麵|滿漢大餐|來一客|雞汁麵|牛肉麵|肉燥麵|肉骨茶麵|合味道|阿[QＱ]|味味[ＡA]|一度贊|大補帖|花雕雞麵|麻油雞麵|日清|農心|三養|出前一丁|統一麵|拌麵|湯麵",
    "飲料": r"飲[料品]|汽水|氣泡|礦泉水|純水|果汁|蔬果汁|可樂|雪碧|米漿|果醋|黑麥汁|舒跑|寶礦力|奶茶|鮮乳|豆漿|保久乳|椰子水|咖啡|[紅綠青烏龍麥]茶|茶飲|茶裏王|純喫茶|十六茶|黑松沙士",
}
EXCLUDE = {
    "泡麵": r"泡麵碗|泡麵鍋|泡麵機|碗公|餐具|收納|調理包|公仔|吊飾|湯碗|生麵條|拌麵醬|湯麵碗",
    "飲料": r"飲料杯|飲料袋|飲料提袋|飲料架|飲料機|吸管|杯套|杯架|咖啡機|咖啡豆|咖啡粉|濾掛|膠囊|茶包|茶葉|茶壺|茶粉|茶磚|濃縮液|清潔|洗衣|"
          r"提袋|手提包|背袋|水壺袋|保冰|保冷|保溫|冰包|冰桶|冰箱|冰[柜櫃]|冷藏箱|飲料[柜櫃桶罐夾壺筒車]|飲料瓶|飲柜|飲櫃|展示[柜櫃]|加熱[柜櫃]|奶茶桶|果汁桶|果汁罐|果汁壺|推車|餐車|果汁機|榨汁|冰沙機|封[口罐]機|洗瓶機|開瓶器|開酒器|瓶扣|噴嘴|握把|冷水壺|涼水壺|水壺|玻璃杯|水杯|啤酒杯|咖啡杯|可樂杯|調酒器|製冰|冰塊|收納|圍裙|椅子|托盤|勺|糖度計|菸灰缸|擺飾|手辦|高爾夫|球桿|果汁筆|筆芯|中性筆|軟糖|汽水糖|風味糖|口香糖|糖果|造型糖|嗶嗶糖|漱口水|膳食纖維|沖泡粉|沖泡飲|固體飲料|奶粉|粉末|支架|紙袋|打包|包裝袋|吐司|訂製|咖啡磚|DIY|禮盒|封口片|刻度杯|仿真|食物模型|濃縮果汁|調味醬",
}
BLOCKED = r"系統維護公告|access denied|verify you are human|確認您是人類|驗證您是人類|captcha|too many requests"

# Read the rendered page and its publicly embedded product metadata.
PAGE_JS = r"""
const content = document.querySelector('main') || document.body;
const meta = {};
for (const element of document.querySelectorAll('meta[content], link[rel=canonical]')) {
  const key = element.getAttribute('property') || element.getAttribute('name') ||
    element.getAttribute('itemprop') || element.getAttribute('rel');
  if (key) meta[key] = element.content || element.href;
}
const heading = [...document.querySelectorAll('h1, [itemprop=name]')]
  .map(e => e.innerText || e.content).find(s => s && s.trim());
const prices = [...content.querySelectorAll(
  '[itemprop=price], [class*=salePrice], [class*=sellingPrice], [class*=priceCurrent], [class*=goodsPrice], .o-prodPrice__price, .price')];
const originals = [...content.querySelectorAll(
  'del, s, [class*=originalPrice], [class*=marketPrice], [class*=listPrice]')];
const value = e => e.content || e.innerText;
return {
  heading, meta,
  prices: prices.map(value).filter(Boolean).slice(0, 8),
  originals: originals.map(value).filter(Boolean).slice(0, 8),
  data: [...document.querySelectorAll('script[type="application/ld+json"]')].map(e => e.textContent),
  body: content.innerText || ''
};
"""
LINKS_JS = r"""
return [...document.querySelectorAll('a[href]')].map(a => {
  const image = a.querySelector('img');
  return [a.href, a.innerText || a.getAttribute('title') || image?.alt || '',
    image ? (image.getAttribute('data-src') || image.currentSrc || image.src) : ''];
});
"""


def clean(value):
    return " ".join(html.unescape(str(value or "")).split())


def money(value):
    match = re.fullmatch(r"(?:NT\$|TWD|\$)?\s*([\d,]+(?:\.\d{1,2})?)\s*元?", clean(value))
    return match[1].replace(",", "") if match else ""


def labeled_price(body, labels):
    match = re.search(rf"(?:{labels})\s*[:：]?\s*(?:NT\$|\$)?\s*([\d,]+(?:\.\d{{1,2}})?)", body)
    return money(match[1]) if match else ""


def product_ref(site, url, title="", image=""):
    parsed = urlsplit(url)
    config = SITES[site]
    host, pattern, query_key = config.HOST, config.PRODUCT_PATH, config.PRODUCT_QUERY
    path = unquote(parsed.path)
    match = re.match(pattern, path, re.I)
    if parsed.scheme != "https" or parsed.hostname != host or not match:
        return None
    if query_key:
        item_id = parse_qs(parsed.query).get(query_key, [""])[0]
        if item_id and not re.fullmatch(r"\d+", item_id):
            return None
        if item_id:
            return (item_id, f"https://{host}/goods/GoodsDetail.jsp?i_code={item_id}")
        if re.fullmatch(r"\d+", path.rsplit("/", 1)[-1]):
            return (path.rsplit("/", 1)[-1], parsed._replace(query="", fragment="").geturl())
        return None
    item_id = match[1]
    canonical = parsed._replace(query="", fragment="").geturl()
    return item_id, canonical


def structured_products(value):
    if isinstance(value, list):
        for element in value:
            yield from structured_products(element)
    if isinstance(value, dict):
        types = value.get("@type", [])
        if "Product" in ([types] if isinstance(types, str) else types or []):
            yield value
        for key in ("@graph", "mainEntity"):
            yield from structured_products(value.get(key))


def strikethrough_price(offers):
    specifications = offers.get("priceSpecification") or []
    for entry in specifications if isinstance(specifications, list) else [specifications]:
        if isinstance(entry, dict) and str(entry.get("priceType", "")).endswith("StrikethroughPrice"):
            price = money(entry.get("price"))
            return "" if price == money(offers.get("price")) else price
    return ""


def embedded_items(soup):
    """Yield (url, title, image, category path) from search results embedded as JSON (Rakuten)."""
    for script in soup.select('script[type="application/json"]'):
        try:
            value = json.loads(script.string or "")
            for key in ("initialData", "searchPage", "result", "items"):
                value = value[key]
            for item in value:
                if item.get("itemUrl"):
                    path = item.get("rakutenCategoryNamePath")
                    yield (item["itemUrl"], item.get("itemName") or "", item.get("itemImageUrl") or "",
                           tuple(path) if isinstance(path, list) else None)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue


def image_url(value, base):
    if isinstance(value, list):
        return next((url for entry in value if (url := image_url(entry, base))), "")
    if isinstance(value, dict):
        value = value.get("contentUrl") or value.get("url")
    result = urljoin(base, value) if isinstance(value, str) and value.strip() else ""
    if urlsplit(result).scheme in ("http", "https"):
        return result
    return ""


def name_matches(category, name):
    return bool(re.search(MATCH[category], name, re.I)) and not re.search(EXCLUDE[category], name, re.I)


def category_matches(site, category, path):
    """Check a listing's category path against the platform's CATEGORY_PATHS; unknown paths pass."""
    prefixes = getattr(SITES[site], "CATEGORY_PATHS", {}).get(category)
    if not prefixes or path is None:
        return True
    return any(path[:len(prefix)] == tuple(prefix) for prefix in prefixes)


def product_row(site, category, reference, page, listing_image, listing_title=""):
    item_id, url = reference
    meta = page["meta"]
    body = page["body"]
    product = {}
    for raw in page["data"]:
        try:
            product = next(structured_products(json.loads(raw)), {})
        except (TypeError, ValueError):
            continue
        if product:
            break
    name = clean(product.get("name") or page.get("heading") or meta.get("og:title"))
    card = re.match(r"(.+?)\s*(?:NT\$|\$)\s*([\d,]+)", clean(listing_title)) if site == "愛買" else None
    if card and not re.search(MATCH[category], name, re.I):
        name = clean(card[1])
    if not name or not name_matches(category, name):
        return None
    lines = [clean(line) for line in body.splitlines() if clean(line)]
    name_index = next((i for i, line in enumerate(lines) if line == name), None)
    nearby = lines[name_index + 1:name_index + 7] if name_index is not None else []
    offers = product.get("offers")
    if isinstance(offers, list):
        offers = offers[0] if len(offers) == 1 else {}
    offers = offers if isinstance(offers, dict) else {}
    sale = (money(offers.get("price")) or money(meta.get("product:price:amount"))
            or money(meta.get("price")) or labeled_price(body, "促銷價|特價|售價|網路價|優惠價")
            or next((price for value in page["prices"] if (price := money(value))), "")
            or next((money(line) for line in nearby
                     if line.startswith(("$", "NT$")) and money(line)), "")
            or (money(card[2]) if card else ""))
    original = (money(meta.get("product:original_price:amount"))
                or strikethrough_price(offers)
                or labeled_price(body, "原價|市價|定價|建議售價")
                or next((price for value in page["originals"] if (price := money(value))), ""))
    availability = str(offers.get("availability") or meta.get("product:availability") or "").lower()
    stock = {"instock": "有現貨", "outofstock": "缺貨", "soldout": "售完",
             "preorder": "預購", "limitedavailability": "庫存有限",
             "discontinued": "已下架", "in stock": "有現貨", "out of stock": "缺貨"}
    status = stock.get(availability.rstrip("/").rsplit("/", 1)[-1], "")
    if not status:
        status = next((line for line in lines if re.fullmatch(
            r"已售完|售完|補貨中|缺貨中|暫時缺貨|貨到通知|已下架|現貨供應|有庫存|可預購", line)), "")
        if not status and any(line in ("加入購物車", "放入購物車", "直接購買", "立即購買") for line in lines):
            status = "頁面顯示可購買"
    shipping = []
    for index, line in enumerate(lines):
        if re.search(r"運費|免運|配送方式|配送費|宅配費|物流費", line) and len(line) <= 180:
            if line in ("運費", "運費說明", "配送方式") and index + 1 < len(lines):
                line += " " + lines[index + 1]
            if line not in shipping:
                shipping.append(line)
    number = re.search(r"(?:商品編號|貨號)\s*[:：]\s*([A-Za-z0-9_-]+)", body)
    product_number = product.get("sku") or meta.get("sku") or (number[1] if number else item_id)
    picture = image_url(product.get("image") or meta.get("og:image") or listing_image, url)
    if not (product or sale or status) or not (sale or picture):
        return None
    return dict(zip(FIELDS, (
        category, site, clean(product_number), name, sale, original, status,
        " | ".join(shipping[:5]), datetime.now(timezone.utc).isoformat(timespec="seconds"),
        url, picture,
    )))


def listing_urls(site, category, products=None):
    """Yield (listing URL, product keyword). Keyword is None in the default mode."""
    config = SITES[site]
    if products is not None:
        if config.SEARCH_URL:
            for term in products.get(category, ()):
                yield config.SEARCH_URL.format(q=quote(term)), term
        return
    for url in config.CATEGORY_URLS[category]:
        yield url, None
    if config.SEARCH_URL:
        for term in TERMS[category]:
            yield config.SEARCH_URL.format(q=quote(term)), None


def compact(text):
    """Lower-case text without spaces or punctuation, for keyword matching."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text)).lower()


def read_products(path):
    """Read a product list: '# 泡麵' / '# 飲料' headers, then one search keyword per line.

    Other lines starting with # are comments."""
    products, category = {}, None
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            if line.lstrip("#").strip() in TERMS:
                category = line.lstrip("#").strip()
                products.setdefault(category, [])
            continue
        elif category is None:
            raise ValueError(f"{path}:{number} 第一個商品前要先寫品項，例如「# 泡麵」")
        elif line not in products[category]:
            products[category].append(line)
    return products


def open_page(driver, url, delay):
    driver.get(url)
    time.sleep(delay)
    title = driver.title
    body = driver.execute_script("return (document.body?.innerText || '').slice(0, 1200)")
    if re.search(BLOCKED, title + "\n" + body, re.I):
        raise SiteUnavailable(f"{title} · {driver.current_url}")


class SiteUnavailable(Exception):
    pass


def candidates(driver, site, limit, pages, delay):
    from selenium.common.exceptions import WebDriverException
    from selenium.webdriver.common.by import By

    seen = {}
    scroll_listing = site == pxgo.NAME
    for page_index in range(pages):
        previous_count = len(seen)
        previous_bottom = None
        for _ in range(80 if scroll_listing else 14):
            for url, title, image in driver.execute_script(LINKS_JS):
                reference = product_ref(site, url, title, image)
                if reference:
                    seen.setdefault(reference[1], (reference, image, title))
            if len(seen) >= limit:
                return list(seen.values())[:limit]
            if scroll_listing:
                bottom_height = driver.execute_script("""
                    let panel = document.querySelector('a[href*="/hourArrive/goods/"]')
                        ?.closest('.overflow-auto');
                    panel ??= document.scrollingElement;
                    panel.scrollTop += Math.max(300, panel.clientHeight * .8);
                    return panel.scrollTop + panel.clientHeight >= panel.scrollHeight - 5
                        ? panel.scrollHeight : null;
                """)
                bottom = (bottom_height, len(seen)) if bottom_height is not None else None
                if bottom is not None and bottom == previous_bottom:
                    break
                previous_bottom = bottom
                time.sleep(max(delay, 2.0) if bottom is not None else min(delay, 1.0))
                continue
            at_bottom = driver.execute_script(
                "window.scrollBy(0, Math.max(600, innerHeight * .8));"
                "return scrollY + innerHeight >= document.documentElement.scrollHeight - 5;"
            )
            time.sleep(min(delay, 1.0))
            if at_bottom:
                for url, title, image in driver.execute_script(LINKS_JS):
                    reference = product_ref(site, url, title, image)
                    if reference:
                        seen.setdefault(reference[1], (reference, image, title))
                break
        if page_index + 1 >= pages or (page_index and len(seen) == previous_count):
            break
        controls = driver.find_elements(By.XPATH, """
            //a[@rel='next'] |
            //*[self::a or self::button][
              contains(@aria-label,'下一頁') or contains(@title,'下一頁') or
              @aria-label='Next' or contains(@class,'pagination-next') or contains(@class,'pagination__next') or
              normalize-space(.)='下一頁' or normalize-space(.)='下一页' or
              normalize-space(.)='載入更多' or normalize-space(.)='顯示更多商品' or
              normalize-space(.)='看更多商品']
        """)
        for control in controls:
            if (control.is_displayed() and control.is_enabled()
                    and control.get_attribute("aria-disabled") != "true"):
                try:
                    driver.execute_script("arguments[0].scrollIntoView({block:'center'})", control)
                    control.click()
                except WebDriverException:
                    continue
                time.sleep(delay)
                break
        else:
            break
    return list(seen.values())[:limit]


class PageReadError(Exception):
    pass


class SeleniumTransport:
    def __init__(self, browser, delay):
        from selenium import webdriver
        from selenium.common.exceptions import WebDriverException

        self.error = WebDriverException
        self.delay = delay if delay is not None else 2
        options = webdriver.EdgeOptions() if browser == "edge" else webdriver.ChromeOptions()
        options.page_load_strategy = "eager"
        browser_class = webdriver.Edge if browser == "edge" else webdriver.Chrome
        try:
            self.driver = browser_class(options=options)
            self.driver.set_page_load_timeout(35)
        except WebDriverException as exc:
            raise PageReadError(str(exc)) from exc

    def listing(self, url, site, limit, pages):
        try:
            open_page(self.driver, url, self.delay)
            return [(*entry, None) for entry in candidates(self.driver, site, limit, pages, self.delay)]
        except self.error as exc:
            raise PageReadError(str(exc)) from exc

    def product(self, url):
        try:
            open_page(self.driver, url, self.delay)
            return self.driver.execute_script(PAGE_JS)
        except self.error as exc:
            raise PageReadError(str(exc)) from exc

    def close(self):
        self.driver.quit()


class HttpTransport:
    def __init__(self, delay):
        import requests
        from bs4 import BeautifulSoup

        self.parse = BeautifulSoup
        self.error = requests.RequestException
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "ShopProductCollector/1.0",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "zh-TW,zh;q=0.9",
        })
        self.delay = delay if delay is not None else 0.5
        self.next_request = 0.0

    def fetch(self, url):
        time.sleep(max(0, self.next_request - time.monotonic()))
        try:
            response = self.session.get(url, timeout=(8, 20))
            if response.status_code in (403, 429, 503):
                raise SiteUnavailable(f"HTTP {response.status_code} · {response.url}")
            response.raise_for_status()
        except self.error as exc:
            raise PageReadError(str(exc)) from exc
        finally:
            self.next_request = time.monotonic() + self.delay
        soup = self.parse(response.content, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        opening = " ".join(soup.stripped_strings)[:1200]
        if re.search(BLOCKED, title + " " + opening, re.I):
            raise SiteUnavailable(f"{title} · {response.url}")
        return soup, response.url

    def listing(self, url, site, limit, pages):
        found = {}
        visited = set()
        for _ in range(pages):
            if url in visited:
                break
            visited.add(url)
            soup, base = self.fetch(url)
            embedded = []
            paths = {}
            for link, title, picture, path in embedded_items(soup):
                reference = product_ref(site, urljoin(base, link), title, picture)
                if reference:
                    embedded.append((reference, picture, title))
                    paths.setdefault(reference[1], path)
            for link in soup.select("a[href]"):
                image = link.find("img")
                picture = (image.get("data-src") or image.get("src") or "") if image else ""
                title = link.get_text(" ", strip=True) or link.get("title", "") or (image.get("alt", "") if image else "")
                reference = product_ref(site, urljoin(base, link["href"]), title, picture)
                if reference:
                    found.setdefault(reference[1], (reference, image_url(picture, base), title,
                                                    paths.get(reference[1])))
                if len(found) >= limit:
                    return list(found.values())
            for reference, picture, title in embedded:
                found.setdefault(reference[1], (reference, image_url(picture, base), title,
                                                paths.get(reference[1])))
                if len(found) >= limit:
                    return list(found.values())
            next_page = soup.select_one("link[rel=next][href], a[rel=next][href], a[aria-label='下一頁'][href]")
            if not next_page and site == carrefour.NAME:
                next_page = soup.select_one('#pagination li:not(.disabled) > a[onclick]:has(img[alt="next"])')
                if next_page:
                    target = re.fullmatch(r"p_page\('([^']+)'\);?", next_page["onclick"].strip())
                    if not target:
                        break
                    url = urljoin(base, target[1])
                    if urlsplit(url).scheme != "https" or urlsplit(url).netloc != urlsplit(base).netloc:
                        break
                    continue
            if not next_page:
                next_page = next((link for link in soup.select("a[href]")
                                  if link.get_text(strip=True) in ("下一頁", "Next", "›", "❯")), None)
            if not next_page:
                break
            url = urljoin(base, next_page["href"])
            if urlsplit(url).netloc != urlsplit(base).netloc:
                break
        return list(found.values())

    def product(self, url):
        soup, base = self.fetch(url)
        meta = {}
        for element in soup.select("meta[content]"):
            key = element.get("property") or element.get("name") or element.get("itemprop")
            if key:
                meta[key] = element["content"]
        content = soup.find("main") or soup.body or soup
        heading = content.select_one("h1, [itemprop=name]")
        def values(selector):
            return [element.get("content") or element.get_text(" ", strip=True)
                    for element in content.select(selector)[:8]]
        return {
            "heading": (heading.get("content") or heading.get_text(" ", strip=True)) if heading else "",
            "meta": meta,
            "prices": values("[itemprop=price], [class*=salePrice], [class*=sellingPrice], [class*=priceCurrent], [class*=goodsPrice], .o-prodPrice__price, .price"),
            "originals": values("del, s, [class*=originalPrice], [class*=marketPrice], [class*=listPrice]"),
            "data": [element.string or "" for element in soup.select('script[type="application/ld+json"]')],
            "body": content.get_text("\n", strip=True),
        }

    def close(self):
        self.session.close()


def csv_cell(value):
    return "'" + value if str(value).lstrip().startswith(("=", "+", "-", "@")) else value


def collect(transport, site, category, writer, output, args):
    count = 0
    skipped = 0
    off_category = 0
    unmatched = 0
    attempted = set()
    loaded = {}   # url -> row, so a page found again under another keyword is not fetched twice
    saved = set()
    if args.products is not None and not SITES[site].SEARCH_URL:
        logging.warning("[%s / %s] 沒有搜尋網址，商品清單模式略過此平台。", site, category)
        return 0
    for listing, keyword in listing_urls(site, category, args.products):
        limit = args.per_product if keyword else args.limit
        found = 0   # rows saved from this listing in product mode
        logging.info("[%s / %s] %s%s", site, category, listing, f"（{keyword}）" if keyword else "")
        try:
            links = transport.listing(listing, site, max(36, limit * 3), args.pages)
        except PageReadError as exc:
            logging.warning("列表讀取失敗 · %s", str(exc).splitlines()[0])
            continue
        logging.info("[%s / %s] 找到 %d 個候選商品連結。", site, category, len(links))
        for reference, picture, title, path in links:
            item_id, url = reference
            if url in attempted and url not in loaded:
                continue
            attempted.add(url)
            if url not in loaded:
                if not category_matches(site, category, path):
                    off_category += 1
                    continue
                # Rakuten listings carry full product names, so skip mismatches before loading pages.
                if site == "樂天" and title and not name_matches(category, title):
                    skipped += 1
                    continue
                try:
                    page = transport.product(url)
                    loaded[url] = product_row(site, category, reference, page, picture, title)
                except PageReadError as exc:
                    logging.warning("商品讀取失敗 · %s · %s", url, str(exc).splitlines()[0])
                    continue
            row = loaded[url]
            if not row:
                continue
            # Search results include ads and related items; keep only names containing the keyword.
            if keyword and compact(keyword) not in compact(row["品名"]):
                unmatched += 1
                continue
            key = row["商品編號"] if site != "樂天" and row["商品編號"] else url
            if key in saved:
                continue
            saved.add(key)
            writer.writerow({field: csv_cell(value) for field, value in row.items()})
            output.flush()
            count += 1
            found += 1
            if keyword and found == limit:
                break
            if not keyword and count == args.limit:
                break
        if args.products is None and count == args.limit:
            break
    if unmatched:
        logging.info("[%s / %s] 品名不含搜尋商品名，略過 %d 個。", site, category, unmatched)
    if off_category:
        logging.info("[%s / %s] 依平台分類略過 %d 個商品。", site, category, off_category)
    if skipped:
        logging.info("[%s / %s] 依列表品名略過 %d 個商品。", site, category, skipped)
    if not attempted:
        logging.warning("[%s / %s] 找不到商品頁連結。", site, category)
    return count


def publish(part, path, header_size):
    """Replace the CSV only when new rows exist, so an empty run keeps old data."""
    if part.stat().st_size <= header_size and path.exists():
        part.unlink()
        logging.warning("%s 無新增商品，保留原有檔案。", path.name)
        return
    try:
        part.replace(path)
    except PermissionError:
        logging.error("無法更新 %s，檔案可能正被開啟。新資料在 %s。", path, part)


def main(argv=None, *, platform=None):
    parser = argparse.ArgumentParser(description="採集泡麵與飲料，momo 與全聯小時達使用 Selenium，其餘平台使用 HTTP。")
    if platform is None:
        parser.add_argument("--platform", choices=SITES, action="append", help="指定平台，可重複。預設全部。")
    parser.add_argument("--category", choices=TERMS, help="指定品項，預設兩種都抓。")
    parser.add_argument("--limit", type=int, default=100, choices=range(1, 101),
                        metavar="1–100", help="每平台每品項上限，預設 100。")
    parser.add_argument("--pages", type=int, default=8, help="每個搜尋入口最多掃描的頁數。")
    parser.add_argument("--delay", type=float, default=None, help="指定查詢間隔秒數，預設 HTTP 0.5、Selenium 2。")
    parser.add_argument("--browser", choices=("chrome", "edge"), default="edge")
    parser.add_argument("--out", type=Path, default=Path("output"))
    parser.add_argument("--products", type=Path, metavar="清單檔",
                        help="商品清單模式：用清單裡的商品名稱搜尋，結果寫到 output/products/，不影響原本的 CSV。")
    parser.add_argument("--per-product", type=int, default=15, choices=range(1, 51), metavar="1–50",
                        help="商品清單模式下，每個商品名稱最多收幾筆，預設 15。")
    args = parser.parse_args(argv)
    if args.pages < 1 or (args.delay is not None and not 0.5 <= args.delay <= 60):
        parser.error("--pages 須為正數，--delay 須介於 0.5 和 60。")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.products is not None:
        try:
            args.products = read_products(args.products)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        # Keep product-list results apart: output/products/ (all platforms) or output/products/<platform>/.
        args.out = (args.out.parent / "products" / args.out.name) if platform is not None else args.out / "products"
    args.out.mkdir(parents=True, exist_ok=True)
    platforms = [platform] if platform is not None else list(dict.fromkeys(args.platform or SITES))
    completed = False
    try:
        from contextlib import ExitStack

        with ExitStack() as stack:
            outputs = {}
            categories = (args.category,) if args.category else TERMS
            for category in categories:
                path = args.out / f"{category}.csv"
                part = path.with_name(path.name + ".part")
                output = part.open("w", encoding="utf-8-sig", newline="")
                writer = csv.DictWriter(output, fieldnames=FIELDS)
                writer.writeheader()
                output.flush()
                # Callbacks run last-in first-out: the file closes before it is published.
                stack.callback(publish, part, path, part.stat().st_size)
                stack.callback(output.close)
                outputs[category] = writer, output
            for site in platforms:
                try:
                    transport = (SeleniumTransport(args.browser, args.delay)
                                 if SITES[site].USES_SELENIUM else HttpTransport(args.delay))
                except (ImportError, PageReadError) as exc:
                    logging.error("[%s] 無法啟動 · %s", site, exc)
                    continue
                stack.callback(transport.close)
                for category, (writer, output) in outputs.items():
                    before = output.tell()
                    try:
                        count = collect(transport, site, category, writer, output, args)
                    except SiteUnavailable as exc:
                        logging.warning("[%s / %s] %s。%s", site, category, exc,
                                        "已存入部分商品。" if output.tell() > before else "本組無新增商品。")
                    else:
                        completed = True
                        logging.info("[%s / %s] 寫入 %d 筆。", site, category, count)
    except KeyboardInterrupt:
        logging.info("已停止。CSV 保留已寫入的商品。")
        return 130
    logging.info("CSV 目錄：%s", args.out.resolve())
    return 1 if platform is not None and not completed else 0


if __name__ == "__main__":
    raise SystemExit(main())
