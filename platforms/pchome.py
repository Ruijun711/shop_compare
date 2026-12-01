NAME = 'PChome'
HOST = '24h.pchome.com.tw'
PRODUCT_PATH = '^/prod/([^/]+)'
PRODUCT_QUERY = None
SEARCH_URL = 'https://24h.pchome.com.tw/search/?q={q}'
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

    raise SystemExit(run(NAME, "pchome"))
