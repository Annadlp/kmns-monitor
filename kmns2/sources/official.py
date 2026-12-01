"""Официальные источники, доступные из Армении: pravo.gov.ru, regulation.gov.ru, ФАДН.
Парсеры перенесены из v1 (они работали) и приведены к общему формату."""
from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..fetch import get
from ..textutil import parse_date

PRAVO = "http://publication.pravo.gov.ru"
PRAVO_BLOCKS = [
    # (код раздела, подпись). Сначала пробуем ленту последних документов /documents/block/<код>,
    # она не обнуляется в начале месяца; если ее нет, берем /documents/<код>/weekly.
    ("president", "Президент"),
    ("government", "Правительство"),
    ("foiv266", "Минсельхоз"),
    ("foiv090", "Минприроды"),
    ("foiv264", "Минвостокразвития"),
    ("foiv345", "ФАДН"),
    ("foiv270", "Росрыболовство"),
    ("foiv096", "Рослесхоз"),
]
_PUB = re.compile(r"Дата опубликования:\s*(\d{2}\.\d{2}\.\d{4})")


def parse_pravo_page(html: str, label: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    items, seen = [], set()
    for a in soup.select("a[href*='/document/']"):
        href = urljoin(PRAVO, a.get("href", ""))
        if not re.search(r"/document/\d{10,}", href) or href in seen:
            continue
        # карточка документа: поднимаемся до блока, где есть и название, и дата опубликования
        box = a
        for _ in range(4):
            if box.parent is None or _PUB.search(box.get_text(" ", strip=True)):
                break
            box = box.parent
        ctx = box.get_text(" ", strip=True)
        title = a.get_text(" ", strip=True)
        if len(title) < 15:
            continue
        seen.add(href)
        m = _PUB.search(ctx)
        text = _PUB.sub("", ctx).replace("Скачать PDF", "").strip() or title
        items.append({"source": "pravo.gov.ru", "ext_id": href, "url": href,
                      "title": f"{label}: {title}", "text": text,
                      "published": parse_date(m.group(1)) if m else parse_date(ctx),
                      "official_act": 1})
    return items


def pravo(pages: int = 2) -> list[dict]:
    items, errors, answered = [], [], 0
    for code, label in PRAVO_BLOCKS:
        got = None
        for path in (f"documents/block/{code}", f"documents/{code}/weekly"):
            try:
                html = get(f"{PRAVO}/{path}").text
            except Exception as e:
                errors.append(f"{label} {path}: {e}")
                continue
            answered += 1
            got = parse_pravo_page(html, label)
            for i in range(2, pages + 1):
                if not got or "block" not in path:
                    break
                try:
                    got += parse_pravo_page(get(f"{PRAVO}/{path}", params={"index": i}).text, label)
                except Exception:
                    break
            if got:
                break
        items += got or []
    if not answered:
        raise RuntimeError("; ".join(errors[:3]))
    if not items:
        raise RuntimeError(f"разделов ответило {answered}, но ссылок на документы нет")
    return items


REG_SEARCH = "https://regulation.gov.ru/projects/List/AdvancedSearch"
REG_TERMS = ["коренных малочисленных", "традиционного рыболовства", "традиционной охоты",
             "оленеводства", "исконной среды обитания", "территорий традиционного природопользования"]


def regulation() -> list[dict]:
    items, ok = [], False
    for term in REG_TERMS:
        try:
            r = get(REG_SEARCH, method="POST", json={"Name": term, "SortColumn": "PublicationDate",
                                                     "SortAscending": False, "PageSize": 20, "Page": 1},
                    headers={"Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest"})
            data = r.json()
            ok = True
        except Exception:
            continue
        for d in data.get("Data", data.get("data", [])) or []:
            npa = d.get("ID") or d.get("Id")
            title = d.get("Name") or ""
            if not title:
                continue
            stage = d.get("CurrentStageName") or d.get("Status") or ""
            url = f"https://regulation.gov.ru/projects#npa={npa}" if npa else REG_SEARCH
            items.append({"source": "regulation.gov.ru", "ext_id": f"{npa}:{stage}", "url": url,
                          "title": f"Проект НПА: {title}",
                          "text": f"{title}. Разработчик: {d.get('DeveloperOrganizationName', '')}. Стадия: {stage}."
                                  + (" Публичное обсуждение." if "обсужд" in stage.lower() else ""),
                          "published": (d.get("PublicationDate") or "")[:10]})
    if not ok:
        raise RuntimeError("regulation.gov.ru: поиск не ответил")
    return items


def fadn() -> list[dict]:
    items = []
    for url, kind in (("https://fadn.gov.ru/news/", "Новость ФАДН"), ("https://fadn.gov.ru/documents/", "Документ ФАДН")):
        soup = BeautifulSoup(get(url).text, "lxml")
        for a in soup.select("a[href]"):
            href = urljoin(url, a["href"])
            title = a.get_text(" ", strip=True)
            if len(title) < 25 or "fadn.gov.ru" not in href or href.rstrip("/") == url.rstrip("/"):
                continue
            if not re.search(r"/(news|documents)/", href):
                continue
            ctx = a.find_parent().get_text(" ", strip=True) if a.find_parent() else ""
            items.append({"source": "fadn.gov.ru", "ext_id": href, "url": href, "title": f"{kind}: {title}",
                          "text": title, "published": parse_date(ctx)})
    return items
