"""Прямой доступ к карточкам законопроектов sozd.duma.gov.ru.

Работает только с российского IP (после настройки VPN на сервере, переменная KMNS_RU_DIRECT=1).
Без VPN модуль не вызывается: статусы законопроектов собираются из «Парламентской газеты»,
Telegram-каналов Думы и СФ и новостных лент.
Разбор карточки сделан осторожно: из текста страницы берутся строки с датами, и в каждой ищется стадия."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from ..fetch import get
from ..textutil import DATE_NUM, detect_stages


def bill_card(number: str) -> list[dict]:
    url = f"https://sozd.duma.gov.ru/bill/{number}"
    soup = BeautifulSoup(get(url, timeout=40).text, "lxml")
    title_el = soup.find(id="oz_name") or soup.find("h1")
    title = title_el.get_text(" ", strip=True) if title_el else f"Законопроект № {number}"
    items = []
    for row in soup.find_all(["tr", "div", "li"]):
        txt = row.get_text(" ", strip=True)
        if len(txt) > 400 or not DATE_NUM.search(txt) or not detect_stages(txt):
            continue
        d = DATE_NUM.search(txt)
        iso = f"{d['y']}-{d['m']}-{int(d['d']):02d}"
        tail = re.sub(r"\W+", "", txt)[:40]
        ext = f"{number}:{iso}:{tail}"
        items.append({"source": "sozd.duma.gov.ru", "ext_id": ext, "url": url,
                      "title": f"Законопроект № {number}: {title}",
                      "text": f"Законопроект № {number} «{title}». {txt}", "published": iso, "official_bill": 1})
    return items
