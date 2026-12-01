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
    # (раздел, подпись). Ведомства из v1 + федеральные блоки.
    ("documents/foiv266/monthly", "Минсельхоз"),
    ("documents/foiv090/monthly", "Минприроды"),
    ("documents/foiv264/monthly", "Минвостокразвития"),
    ("documents/foiv345/monthly", "ФАДН"),
    ("documents/foiv270/monthly", "Росрыболовство"),
    ("documents/foiv096/monthly", "Рослесхоз"),
    ("documents/block/president/monthly", "Президент"),
    ("documents/block/government/monthly", "Правительство"),
]


def pravo() -> list[dict]:
    items, errors, answered = [], [], 0
    for path, label in PRAVO_BLOCKS:
        try:
            soup = BeautifulSoup(get(f"{PRAVO}/{path}").text, "lxml")
            answered += 1
        except Exception as e:
            errors.append(f"{label}: {e}")
            continue
        for a in soup.select("a[href*='/document/']"):
            title = a.get_text(" ", strip=True)
            if len(title) < 15:
                continue
            href = urljoin(PRAVO, a.get("href", ""))
            ctx = a.find_parent().get_text(" ", strip=True) if a.find_parent() else ""
            items.append({"source": "pravo.gov.ru", "ext_id": href, "url": href,
                          "title": f"{label}: {title}", "text": title, "published": parse_date(ctx),
                          "official_act": 1})
    if not answered:
        raise RuntimeError("; ".join(errors[:3]))
    if not items:
        raise RuntimeError(f"разделов ответило {answered}, но документов на страницах нет (сайт отдает данные иначе)")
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
