"""全聯小時達（shop.pxgo.com.tw），以 Selenium 讀取。全聯已同意採集（2026-12-03 確認）。"""
NAME = '全聯小時達'
HOST = 'shop.pxgo.com.tw'
PRODUCT_PATH = r'^/hourArrive/goods/([0-9-]+)/?$'
PRODUCT_QUERY = None
# 搜尋網址尚未驗證：若執行時「找到 0 個候選商品連結」，請在瀏覽器搜尋一次，
# 把網址列的網址貼回來，關鍵字的位置換成 {q}。
SEARCH_URL = 'https://shop.pxgo.com.tw/hourArrive/search?keyword={q}'
CATEGORY_URLS = {
    '泡麵': ('https://shop.pxgo.com.tw/hourArrive/category/87176-790001',),
    '飲料': (
        'https://shop.pxgo.com.tw/hourArrive/category/87129-797001',  # 冷藏咖啡／茶
        'https://shop.pxgo.com.tw/hourArrive/category/87130-797002',  # 冷藏果汁
        'https://shop.pxgo.com.tw/hourArrive/category/87192-305001',  # 水氣泡水
        'https://shop.pxgo.com.tw/hourArrive/category/87199-581002',  # 常溫乳品
        'https://shop.pxgo.com.tw/hourArrive/category/87194-307001',  # 常溫茶
        'https://shop.pxgo.com.tw/hourArrive/category/87202-798001',  # 提神碳酸
        'https://shop.pxgo.com.tw/hourArrive/category/87201-799003',  # 運動乳酸
    ),
}
USES_SELENIUM = True


if __name__ == "__main__":
    if __package__:
        from ._cli import run
    else:
        from _cli import run

    raise SystemExit(run(NAME, "pxmart_pxgo"))
