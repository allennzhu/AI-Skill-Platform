import re

import httpx
from bs4 import BeautifulSoup

from app.news_digest.collectors.base import DEFAULT_HEADERS, decode_response_text

http = httpx.Client(timeout=25, follow_redirects=True, headers=DEFAULT_HEADERS)
r = http.get("https://36kr.com/search/articles/%E5%85%B7%E8%BA%AB%E6%99%BA%E8%83%BD")
html = decode_response_text(r)
Path = __import__("pathlib").Path
Path("tmp_kr36.html").write_text(html[:50000], encoding="utf-8")
print("len", len(html), "next", "__NEXT_DATA__" in html, "p/", html.count("/p/"))
soup = BeautifulSoup(html, "lxml")
print("a tags", len(soup.find_all("a", href=True)))
for a in soup.find_all("a", href=True)[:20]:
    print(repr(a.get_text(" ", strip=True)[:40]), a["href"][:80])
