NAME = '全聯'
HOST = 'pxbox.es.pxmart.com.tw'
PRODUCT_PATH = r'^/product/(\d+)/?$'
PRODUCT_QUERY = None
SEARCH_URL = ''
CATEGORY_URLS = {
    '泡麵': ('https://pxbox.es.pxmart.com.tw/category/535/573/576', 'https://pxbox.es.pxmart.com.tw/category/535/573'),
    '飲料': tuple(f'https://pxbox.es.pxmart.com.tw/category/500/{number}' for number in (507, 508, 510, 511, 501, 505, 506, 509, 512, 513)),
}
USES_SELENIUM = False


if __name__ == "__main__":
    if __package__:
        from ._cli import run
    else:
        from _cli import run

    raise SystemExit(run(NAME, "pxmart_pxbox"))
