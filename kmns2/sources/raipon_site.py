"""Новости сайта RAIPON (raipon.info). Каждая публикация сохраняется как возможная реакция."""
from __future__ import annotations

from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .. import config
from ..fetch import get
from ..textutil import parse_date


def news(max_new: int = 15, known: set[str] | None = None) -> list[dict]:
    soup = BeautifulSoup(get(config.RAIPON_NEWS).text, "lxml")
    links: list[tuple[str, str]] = []
    for a in soup.select("a[href*='/press-tsentr/novosti/']"):
        href = urljoin(config.RAIPON_SITE, a["href"]).split("#")[0].split("?")[0]
        title = a.get_text(" ", strip=True)
        if href.rstrip("/").endswith("/novosti") or len(title) < 15:
            continue
        if href not in [h for h, _ in links]:
            links.append((href, title))
    items = []
    for href, title in links:
        if known and href in known:
            continue
        if len(items) >= max_new:
            break
        try:
            page = BeautifulSoup(get(href).text, "lxml")
        except Exception:
            continue
        body = page.find("article") or page.find(class_=lambda c: c and ("detail" in c or "content" in c)) or page.body
        text = " ".join(p.get_text(" ", strip=True) for p in body.find_all("p")) if body else ""
        date = parse_date(page.get_text(" ", strip=True)[:3000])
        items.append({"source": "raipon.info", "ext_id": href, "url": href, "title": f"RAIPON: {title}",
                      "text": f"{title}. {text}"[:20000], "published": date, "is_raipon": 1})
    return items
