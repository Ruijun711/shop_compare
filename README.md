# 泡麵與飲料爬蟲

> **使用聲明**：本專案僅供學術用途，不用於商業用途。

在本資料夾開啟 PowerShell，使用 Python 3.10 以上。安裝套件後執行程式。

```powershell
python -m pip install -r requirements.txt
python -X utf8 crawler.py --out output_new
```

平常也可以直接執行 `python crawler.py`，預設將結果存到 `output`。採集中先寫入 `.csv.part`，結束時有新商品才取代同名 CSV，0 筆時保留舊檔。使用不同目錄可保留舊結果。

- momo 與全聯小時達使用 Selenium，預設開啟 Edge，可用 `--browser chrome` 改用 Chrome。第一次執行時，Selenium 可能需要下載相符的瀏覽器驅動。
- 全聯、愛買、家樂福、PChome、樂天使用 HTTP 連線重用與 HTML 解析。HTTP 模式可讀取伺服器直接傳回的 HTML 與商品中繼資料。若網站只在執行 JavaScript 後才顯示商品，該搜尋入口可能回傳 0 筆。終端機會顯示候選連結與寫入筆數。
- 七個平台的搜尋和商品網址規則分別維護在 `platforms/`。全聯使用全電商（`pxbox.es.pxmart.com.tw`），只讀取分類頁，每個分類頁的 HTML 只提供前 20 筆，泡麵可能不足 100 筆。全聯小時達（`shop.pxgo.com.tw`）以 Selenium 先掃分類頁，再用關鍵字補充。爬蟲會捲動商品列表本身，並在頁底等待更多商品。愛買使用愛買官網連結的樂天直營店，樂天市場結果排除該店。家樂福使用轉址後的萬家福線上購物。
- 每個平台、每個品項各最多 100 筆。程式依商品名稱篩選並去重。飲料以可直接飲用的商品為主。
- 輸出 `泡麵.csv` 和 `飲料.csv`，採用 UTF-8 BOM。金額為新臺幣，商品圖片存網址，採樣時間使用 UTC。頁面未提供的資料留空。
- 網站顯示維護或存取受限時，程式會在終端機回報，並處理其餘平台。按 Ctrl+C 可停止，已寫入的資料會保留，並取代同名的舊 CSV。

只執行單一平台的範例：

```powershell
python -X utf8 crawler.py --platform 愛買 --limit 3 --out amart_preview
python -X utf8 crawler.py --platform momo --limit 3 --out momo_preview
```

家樂福、momo、PChome、全聯、全聯小時達與樂天也可以直接執行各自的檔案。預設將 CSV 寫入 `output/<平台檔名>`，全聯寫入 `output/pxmart_pxbox`，全聯小時達寫入 `output/pxmart_pxgo`，可用 `--out` 指定其他目錄。

```powershell
python -X utf8 platforms/pchome.py --category 飲料 --limit 3
```

## 指定商品採集

用 `products.txt` 列出希望跨平台比較的商品。檔案用 `# 泡麵` 和 `# 飲料` 分類，每行一個搜尋名稱。下例用 PChome 示範，每個搜尋名稱最多保留 15 筆。

```powershell
python -X utf8 platforms/pchome.py --products products.txt --per-product 15
```

品名比對會忽略空白和標點，再套用品項的篩選規則。沒有搜尋入口的愛買和全聯全電商會略過。直接執行 `crawler.py --products products.txt` 時，清單結果預設寫到 `output/products/`。由平台腳本執行時，寫到 `output/products/<平台目錄>/`。

## 清洗與 SQLite

```powershell
python -X utf8 normalize.py --check
python -X utf8 normalize.py
python -X utf8 build_db.py
```

`normalize.py` 讀取設定的各平台目錄和清單採集目錄，把結果合併成 `output/clean/泡麵.csv`、`output/clean/飲料.csv`。同平台同網址保留最先讀到的資料。一般平台目錄先於清單目錄。可用 `--max-age 48` 把超過 48 小時的報價標為不可比價。

`build_db.py` 從清洗後 CSV 重建 `output/泡麵.sqlite` 和 `output/飲料.sqlite`。每個資料庫的 `offers` 存放報價與不可比原因，`variant_comparison` 從有分組鍵的可比價報價中，取同組同規格的最低售價。更新採集資料或清洗規則後，先重跑清洗，再重建 SQLite。

| 品項 | SQLite 單價欄位 | 比價規則 |
| --- | --- | --- |
| 泡麵 | `price_per_pack` | 每份 5–150 元。三口味組且份數為 3 時，上限為每份 250 元。碗、桶、杯為同一類，包、份為同一類，包裝未辨識時歸入份 |
| 飲料 | `price_per_100` | 每 100 ml 或 100 g 為 1–100 元，容量或重量須可解析 |

泡麵 SQLite 保留最小單位及克數文字。多款共用報價的商品會記錄原因，個別款式須有對應的報價才可單獨比較。最新筆數與待處理事項見 [PROGRESS.md](PROGRESS.md)。

## 設計架構

程式分成三層：平台設定、共用流程、頁面讀取。平台檔案只描述「網址長什麼樣子」，抓取、解析、篩選與寫檔都集中在 `crawler.py`。

```mermaid
flowchart TD
    CLI["crawler.py 或 platforms/*.py"] --> MAIN["main：解析參數、開啟 CSV"]
    MAIN --> COLLECT["collect：逐平台、逐品項採集"]
    CONF["platforms/*.py：網址規則"] --> COLLECT
    COLLECT --> URLS["listing_urls：產生分類頁與搜尋頁網址"]
    URLS --> T{"USES_SELENIUM"}
    T -->|True：momo、全聯小時達| S["SeleniumTransport"]
    T -->|False：其餘五個平台| H["HttpTransport"]
    S --> ROW["product_row：解析、篩選、整理欄位"]
    H --> ROW
    ROW --> SAVE["去重後寫入 .csv.part，有資料才取代 CSV"]
```

### 檔案結構

```text
shop/
├─ crawler.py          共用流程、兩種 Transport、解析與 CSV 輸出
├─ products.txt        指定商品搜尋清單
├─ normalize.py        合併原始與清單採集結果，清洗並計算單價
├─ build_db.py         從清洗後 CSV 重建 SQLite
├─ platforms/
│  ├─ _cli.py          單一平台執行入口，輸出到 output/<平台檔名>
│  ├─ pxmart.py        全聯（輸出到 output/pxmart_pxbox/）
│  ├─ pxgo.py          全聯小時達（Selenium，輸出到 output/pxmart_pxgo/）
│  ├─ amart.py         愛買（自帶入口，直接執行時輸出到 output/amart_retry/）
│  ├─ momo.py          momo
│  ├─ carrefour.py     家樂福
│  ├─ pchome.py        PChome
│  └─ rakuten.py       樂天
├─ output/             預設輸出目錄，含各平台單獨執行的子目錄
└─ requirements.txt
```

### 平台設定

每個平台模組提供相同的常數，由 `crawler.py` 的 `SITES` 以平台名稱索引。

| 常數 | 用途 |
| --- | --- |
| `NAME` | 平台名稱，也是 `--platform` 的選項與 CSV 的「平台」值 |
| `HOST` | 商品網址必須符合的網域 |
| `PRODUCT_PATH` | 辨識商品頁路徑的正規表示式 |
| `PRODUCT_QUERY` | 商品編號所在的查詢參數，目前只有 momo 使用 `i_code` |
| `SEARCH_URL` | 搜尋網址樣板，`{q}` 代入關鍵字。空字串代表不使用搜尋 |
| `CATEGORY_URLS` | 各品項的分類頁，順序在搜尋頁之前 |
| `USES_SELENIUM` | 是否使用瀏覽器讀取 |

### 頁面讀取

兩種 Transport 的介面相同，`collect` 不需要知道頁面怎麼取得。

| 方法 | 說明 |
| --- | --- |
| `listing(url, site, limit, pages)` | 掃描列表並翻頁，回傳候選商品的識別資料、圖片與標題 |
| `product(url)` | 讀取商品頁，回傳 `heading`、`meta`、`prices`、`originals`、`data`（JSON-LD）、`body` |
| `close()` | 關閉瀏覽器或連線 |

- `HttpTransport` 共用一個 `requests.Session`，以 BeautifulSoup 解析。列表除了 `<a>` 連結，也讀取頁面內嵌的搜尋結果 JSON（樂天）。請求間隔預設 0.5 秒。
- `SeleniumTransport` 會捲動頁面並點擊下一頁或載入更多，頁面載入後預設等待 2 秒。

### 採集流程

1. `listing_urls` 先產生分類頁，再依 `TERMS` 的關鍵字產生搜尋頁。
2. `product_ref` 檢查連結的網域與路徑，排除非商品頁，並取得商品編號與標準網址。每個入口最多取 `max(36, limit × 3)` 個候選。
3. `product_row` 以 `MATCH` 保留、以 `EXCLUDE` 排除商品，再整理成 CSV 欄位。樂天列表已有完整品名，會先篩選再讀商品頁。
4. `collect` 先以網址避免重複讀取，再以商品編號去重。樂天不同店家的編號可能相同，因此以網址去重。
5. 達到 `--limit` 後換下一個品項。

資料來源依序採用，前者沒有才用後者：

- 售價：JSON-LD、商品 meta、「特價／售價」等文字標籤、價格元素、品名附近的金額。愛買最後再參考列表卡片。
- 原價：商品 meta、JSON-LD 刪除線價格（與售價相同時留空）、「原價／市價」等文字標籤、刪除線或原價元素。
- 供貨：JSON-LD 或 meta、頁面文字。只有購買按鈕時記為「頁面顯示可購買」。

### CSV 欄位

`品項`、`平台`、`商品編號`、`品名`、`售價`、`原價`、`供貨`、`運費說明`、`採樣時間(UTC)`、`網址`、`商品圖片`

`csv_cell` 會在以 `=`、`+`、`-`、`@` 開頭的內容前加上單引號，避免試算表當成公式執行。

### 商品條碼查詢

CSV 的「商品編號」來自平台 SKU、貨號或商品網址。若要用商品條碼（GTIN、EAN 或 UPC）做跨平台比價，可透過以下來源查找或核對。

| 網站 | 用法 |
| --- | --- |
| [Open Food Facts](https://world.openfoodfacts.org/) | 用品牌和品名搜尋食品，再到商品頁查看條碼。資料由社群維護，台灣商品可能查不到。 |
| [GS1 Taiwan 台灣產品電子目錄](https://www.gs1tw.org/twct/web/tdsn.jsp?menuactive=1) | 查詢台灣商品的品名與 GTIN 等資料。查詢入口需要登入。 |
| [Verified by GS1](https://www2.gs1.org/services/verified-by-gs1) | 輸入已知條碼，查詢登記公司。有收錄時也能核對商品資訊。 |

比對時請核對品牌、口味、容量和包裝數量。同款泡麵的單碗與整箱要分開核對。查不到條碼時，可查看商品包裝背面照片上的條碼數字。無法確認時留空。

### 錯誤處理

| 狀況 | 處理方式 |
| --- | --- |
| 單一列表或商品讀取失敗（`PageReadError`） | 記錄警告，繼續下一個 |
| HTTP 403、429、503，或頁面出現維護、驗證訊息（`SiteUnavailable`） | 結束該平台目前品項，繼續下一個品項與其他平台。單一平台入口（愛買除外）若全部品項都因此中斷，結束代碼為 1 |
| 瀏覽器無法啟動或缺少套件 | 記錄錯誤，略過該平台 |
| Ctrl+C | 停止並保留已寫入資料，結束代碼 130 |

程式不嘗試繞過存取限制。CSV 與連線由 `ExitStack` 統一關閉。

### 擴充方式

- **新增平台**：在 `platforms/` 新增模組並定義上述常數，再於 `crawler.py` 匯入並加入 `SITES`。
- **新增品項**：在 `TERMS`、`MATCH`、`EXCLUDE` 加入品項，並在每個平台的 `CATEGORY_URLS` 加入同名的鍵，沒有分類頁時填 `()`。
- **平台特例**：仍留在 `crawler.py`，包括 `product_ref` 的家樂福與 momo 網址、`product_row` 的愛買卡片、`collect` 的樂天去重。使用 `PRODUCT_QUERY` 的新平台需調整 `product_ref` 中寫死的 momo 路徑。
