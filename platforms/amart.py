NAME = '愛買'
HOST = 'www.rakuten.com.tw'
PRODUCT_PATH = '^/shop/amart/product/([^/]+)'
PRODUCT_QUERY = None
SEARCH_URL = ''
CATEGORY_URLS = {
    '泡麵': ('https://www.rakuten.com.tw/shop/amart/category/ca03/', 'https://www.rakuten.com.tw/shop/amart/category/ca03a00/', 'https://www.rakuten.com.tw/shop/amart/category/ca03a01/', 'https://www.rakuten.com.tw/shop/amart/category/ca03a02/'),
    '飲料': ('https://www.rakuten.com.tw/shop/amart/category/da37/', 'https://www.rakuten.com.tw/shop/amart/category/da23/', 'https://www.rakuten.com.tw/shop/amart/category/da24/', 'https://www.rakuten.com.tw/shop/amart/category/da25/', 'https://www.rakuten.com.tw/shop/amart/category/da26/', 'https://www.rakuten.com.tw/shop/amart/category/da27/', 'https://www.rakuten.com.tw/shop/amart/category/da28/', 'https://www.rakuten.com.tw/shop/amart/category/da29/'),
}
USES_SELENIUM = False

if __name__ == "__main__":
    import sys
    from pathlib import Path

    project = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(project))

    from crawler import main

    raise SystemExit(main([
        "--out", str(project / "output" / "amart_retry"),
        *sys.argv[1:], "--platform", NAME,
    ]))
