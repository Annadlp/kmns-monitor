"""Публичные Telegram-каналы через веб-версию https://t.me/s/<канал> (без входа в Telegram)."""
from __future__ import annotations

from bs4 import BeautifulSoup

from ..fetch import get


def parse_page(html: str, channel: str, label: str, is_raipon: bool = False) -> tuple[list[dict], int | None]:
    soup = BeautifulSoup(html, "lxml")
    items, min_id = [], None
    for msg in soup.select("div.tgme_widget_message[data-post]"):
        post = msg["data-post"]                     # "duma_gov_ru/12345"
        try:
            pid = int(post.rsplit("/", 1)[1])
            min_id = pid if min_id is None else min(min_id, pid)
        except (ValueError, IndexError):
            continue
        body = msg.select_one(".tgme_widget_message_text")
        if not body:
            continue
        for br in body.find_all("br"):
            br.replace_with("\n")
        text = body.get_text(" ", strip=False).strip()
        if len(text) < 20:
            continue
        t = msg.select_one("time[datetime]")
        items.append({
            "source": f"tg:{channel}",
            "ext_id": post,
            "url": f"https://t.me/{post}",
            "title": f"{label}: " + text.split("\n", 1)[0][:200],
            "text": text,
            "published": t["datetime"] if t else "",
            "is_raipon": int(is_raipon),
        })
    return items, min_id


def fetch_channel(channel: str, label: str, pages: int = 1, is_raipon: bool = False) -> list[dict]:
    out, before = [], None
    for _ in range(pages):
        url = f"https://t.me/s/{channel}" + (f"?before={before}" if before else "")
        items, min_id = parse_page(get(url).text, channel, label, is_raipon)
        out += items
        if not min_id or min_id <= 1:
            break
        before = min_id
    return out
