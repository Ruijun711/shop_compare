NAME = '家樂福'
HOST = 'online.uni-prosperity.com.tw'
PRODUCT_PATH = r'^/zh/[^/]+/([0-9]+)\.html$'
PRODUCT_QUERY = None
SEARCH_URL = 'https://online.uni-prosperity.com.tw/zh/search?q={q}'
CATEGORY_URLS = {
    '泡麵': (),
    '飲料': (),
}
USES_SELENIUM = False


if __name__ == "__main__":
    if __package__:
        from ._cli import run
    else:
        from _cli import run

    raise SystemExit(run(NAME, "carrefour"))
