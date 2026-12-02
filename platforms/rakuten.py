NAME = '樂天'
HOST = 'www.rakuten.com.tw'
PRODUCT_PATH = '^/shop/(?!amart/)[^/]+/product/([^/]+)'
PRODUCT_QUERY = None
SEARCH_URL = 'https://www.rakuten.com.tw/search/{q}/'
CATEGORY_URLS = {
    '泡麵': ('https://www.rakuten.com.tw/category/11638/', 'https://www.rakuten.com.tw/category/11637/'),
    '飲料': (),
}
USES_SELENIUM = False
# Listing JSON carries rakutenCategoryNamePath; keep only items under these prefixes.
# 瓶裝飲料 holds ready-to-drink items; tea leaves, powders and coffee beans sit elsewhere.
CATEGORY_PATHS = {
    '飲料': (('水與飲料_2096', '瓶裝飲料_2097'),),
}


if __name__ == "__main__":
    if __package__:
        from ._cli import run
    else:
        from _cli import run

    raise SystemExit(run(NAME, "rakuten"))
