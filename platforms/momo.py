NAME = 'momo'
HOST = 'www.momoshop.com.tw'
PRODUCT_PATH = '^/(?:goods/GoodsDetail\\.jsp|goods/[^/]+)'
PRODUCT_QUERY = 'i_code'
SEARCH_URL = 'https://www.momoshop.com.tw/search/{q}?viewport=desktop'
CATEGORY_URLS = {
    '泡麵': (),
    '飲料': (),
}
USES_SELENIUM = True


if __name__ == "__main__":
    if __package__:
        from ._cli import run
    else:
        from _cli import run

    raise SystemExit(run(NAME, "momo"))
