"""RSS/Atom-ленты новостей + догрузка полного текста для релевантных материалов."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..fetch import get

ATOM = "{http://www.w3.org/2005/Atom}"


def _clean(html: str) -> str:
    return BeautifulSoup(html or "", "lxml").get_text(" ", strip=True)


def _iso(date: str) -> str:
    if not date:
        return ""
    try:
        return parsedate_to_datetime(date).isoformat()
    except (TypeError, ValueError):
        return date.strip()


def parse_feed(xml: bytes | str, source: str) -> list[dict]:
    root = ET.fromstring(xml if isinstance(xml, bytes) else xml.encode("utf-8"))
    items = []
    for it in root.iter("item"):
        link = (it.findtext("link") or "").strip()
        guid = (it.findtext("guid") or link).strip()
        title = _clean(it.findtext("title") or "")
        desc = _clean(it.findtext("description") or "")
        full = ""
        for child in it:
            if child.tag.endswith("encoded") or child.tag.endswith("full-text") or child.tag == "yandex:full-text":
                full = _clean(child.text or "")
        items.append({"source": source, "ext_id": guid or link, "url": link, "title": title,
                      "text": f"{title}. {full or desc}", "published": _iso(it.findtext("pubDate") or "")})
    for e in root.iter(f"{ATOM}entry"):
        ln = e.find(f"{ATOM}link")
        link = ln.get("href") if ln is not None else ""
        title = _clean(e.findtext(f"{ATOM}title") or "")
        summ = _clean(e.findtext(f"{ATOM}summary") or e.findtext(f"{ATOM}content") or "")
        items.append({"source": source, "ext_id": e.findtext(f"{ATOM}id") or link, "url": link, "title": title,
                      "text": f"{title}. {summ}", "published": e.findtext(f"{ATOM}updated") or ""})
    return items


def discover(html: str, base: str) -> str | None:
    soup = BeautifulSoup(html, "lxml")
    tag = soup.find("link", attrs={"type": re.compile(r"application/(rss|atom)\+xml")})
    return urljoin(base, tag["href"]) if tag and tag.get("href") else None


def fetch_feed(source: str, urls: list[str]) -> list[dict]:
    last_err = None
    for url in urls:
        try:
            r = get(url)
            body = r.content
            if b"<rss" in body[:500] or b"<feed" in body[:500] or b"<?xml" in body[:100]:
                return parse_feed(body, source)
            found = discover(r.text, url)
            if found:
                return parse_feed(get(found).content, source)
        except Exception as e:          # пробуем следующий адрес
            last_err = e
    raise RuntimeError(f"нет ленты для {source}: {last_err}")


def article_text(url: str) -> str:
    """Основной текст статьи: абзацы <p> + метки вроде «Законопроект: № ...» (как у «Парламентской газеты»)."""
    soup = BeautifulSoup(get(url).text, "lxml")
    for bad in soup(["script", "style", "nav", "footer", "header", "aside", "form"]):
        bad.decompose()
    container = soup.find("article") or soup.find(attrs={"itemprop": "articleBody"}) or soup.body or soup
    paras = [p.get_text(" ", strip=True) for p in container.find_all("p")]
    tags = [t.get_text(" ", strip=True) for t in soup.find_all(string=re.compile(r"Законопроект\s*:?\s*№"))]
    text = " ".join([*tags, *[p for p in paras if len(p) > 40]])
    return text[:20000]
