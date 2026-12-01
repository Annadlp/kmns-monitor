"""Сбор -> релевантность -> привязка к инициативам -> события статуса -> реакции RAIPON."""
from __future__ import annotations

import logging
import re

from . import config, db, raipon
from .sources import official, raipon_site, rss, sozd, telegram
from .textutil import (STAGES, act_refs, bill_numbers, detect_stages, relevance, sentences, sphere)

log = logging.getLogger("kmns.pipeline")


# ---------------------------------------------------------------- сбор
def collectors(con):
    """(имя, функция) для всех включенных источников."""
    cs = [("pravo.gov.ru", official.pravo), ("regulation.gov.ru", official.regulation), ("fadn.gov.ru", official.fadn)]
    for ch, label in config.TELEGRAM_CHANNELS.items():
        cs.append((f"tg:{ch}", lambda ch=ch, label=label: telegram.fetch_channel(ch, label)))
    for ch in config.RAIPON_TELEGRAM:
        cs.append((f"tg:{ch}", lambda ch=ch: telegram.fetch_channel(ch, "RAIPON", is_raipon=True)))
    for name, urls in config.RSS_FEEDS.items():
        cs.append((name, lambda name=name, urls=urls: rss.fetch_feed(name, urls)))
    known = {r["ext_id"] for r in con.execute("SELECT ext_id FROM items WHERE source='raipon.info'")}
    cs.append(("raipon.info", lambda: raipon_site.news(known=known)))
    if config.RU_DIRECT:
        active = {r["number"] for r in con.execute(
            "SELECT number FROM initiatives WHERE kind='bill' AND COALESCE(status,'') NOT IN ('signed','rejected','withdrawn')")}
        for n in sorted(active | db.watch_numbers(con)):
            cs.append((f"sozd:{n}", lambda n=n: sozd.bill_card(n)))
    return cs


def collect(con) -> list[dict]:
    out = []
    for name, fn in collectors(con):
        try:
            items = fn()
            db.health(con, name, True, len(items))
            out += items
            log.info("%s: %d", name, len(items))
        except Exception as e:
            db.health(con, name, False, error=str(e))
            log.warning("%s недоступен: %s", name, e)
    return out


# ---------------------------------------------------------------- разбор
_QUOTE = re.compile(r"«([^»]{12,300})»")


def bill_title(text: str, number: str) -> str:
    for s in sentences(text):
        if number in s:
            m = _QUOTE.search(s)
            if m:
                return f"«{m.group(1)}»"
    return ""


def _context(text: str, needle: str) -> str:
    """Предложения, где упомянут номер (для текстов, где номеров несколько)."""
    ss = [s for s in sentences(text) if needle in s]
    return " ".join(ss) or text


def _bill_sphere(ctx: str, whole: str) -> str:
    """Сфера по предложениям с номером, а если там не понятно, то по всему материалу."""
    s = sphere(ctx)
    return whole if s == "other" else s


def _date(item: dict) -> str:
    return (item.get("published") or db.now())[:10]


def process(con, items: list[dict], enrich: bool = True) -> dict:
    stats = {"new_items": 0, "relevant": 0, "new_initiatives": 0, "new_events": 0, "reactions": 0}
    watch = db.watch_numbers(con)
    for it in items:
        score, reason = relevance(f"{it.get('title', '')} {it.get('text', '')}", watch)
        if it.get("is_raipon"):
            score = max(score, 1)          # RAIPON храним всегда, даже без прямых ключевых слов
        # Новости ловим по заголовку/анонсу, а номер законопроекта часто есть только в полном тексте
        if enrich and score >= 2 and it["source"] in config.RSS_FEEDS and not bill_numbers(it.get("text", "")):
            exists = con.execute("SELECT 1 FROM items WHERE source=? AND ext_id=?", (it["source"], it["ext_id"])).fetchone()
            if not exists and it.get("url"):
                try:
                    it["text"] = f"{it['text']} {rss.article_text(it['url'])}"
                except Exception as e:
                    log.info("полный текст недоступен %s: %s", it["url"], e)
        it["relevance"], it["reason"] = score, reason
        item_id, is_new = db.upsert_item(con, it)
        if not is_new:
            continue
        stats["new_items"] += 1
        if score == 0:
            continue
        stats["relevant"] += 1
        linked = link_initiatives(con, it, item_id, stats)
        if it.get("is_raipon"):
            stats["reactions"] += add_reactions(con, it, item_id, linked)
    return stats


def link_initiatives(con, it: dict, item_id: int, stats: dict) -> list[int]:
    text = f"{it.get('title', '')}. {it.get('text', '')}"
    sph = sphere(text)
    targets: list[tuple[int, str]] = []          # (initiative_id, контекст для поиска стадий)

    bills = bill_numbers(text)
    for n in bills:
        ctx = _context(text, n) if len(bills) > 1 else text
        # название берем только из кавычек «…»: заголовок новости названием законопроекта не является
        iid, new = db.get_or_create_initiative(con, f"bill:{n}", "bill", n, bill_title(text, n), _bill_sphere(ctx, sph))
        stats["new_initiatives"] += new
        targets.append((iid, ctx))

    if it.get("relevance", 0) >= 2 and not it.get("is_raipon"):
        for a in act_refs(text):
            if bills and a.kind == "федеральный закон":
                continue
            iid, new = db.get_or_create_initiative(con, a.key, "act", a.number,
                                                   f"{a.kind.capitalize()} № {a.number}"
                                                   + (f" от {a.date[8:10]}.{a.date[5:7]}.{a.date[:4]}" if a.date else ""), sph)
            stats["new_initiatives"] += new
            targets.append((iid, _context(text, a.number)))
            # публикация на pravo.gov.ru сама по себе означает, что акт принят
            if it.get("official_act") and db.add_event(con, iid, "act_adopted", a.date or _date(it), it, item_id, it["title"]):
                stats["new_events"] += 1

    if not targets:      # без номера: ищем уже известную инициативу по совпадению названия
        for r in con.execute("SELECT id, title FROM initiatives WHERE title IS NOT NULL AND title != ''"):
            if raipon.title_match(r["title"], text):
                targets.append((r["id"], text))

    for iid, ctx in targets:
        db.link(con, item_id, iid)
        if it.get("is_raipon"):
            continue         # пересказ RAIPON не является источником статуса, это реакция
        for st in detect_stages(ctx):
            if st == "act_adopted" and not con.execute("SELECT 1 FROM initiatives WHERE id=? AND kind='act'", (iid,)).fetchone():
                continue
            if db.add_event(con, iid, st, _date(it), it, item_id, ctx[:600]):
                stats["new_events"] += 1
    return [iid for iid, _ in targets]


def add_reactions(con, it: dict, item_id: int, initiative_ids: list[int]) -> int:
    rtype = raipon.classify(it.get("text", ""))
    n = 0
    for iid in initiative_ids or [None]:
        first = None
        if iid:
            row = con.execute("SELECT MIN(date) d FROM events WHERE initiative_id=?", (iid,)).fetchone()
            first = row["d"] if row else None
        cur = con.execute("INSERT OR IGNORE INTO reactions(item_id, initiative_id, rtype, lag_days, created) VALUES(?,?,?,?,?)",
                          (item_id, iid, rtype, raipon.lag_days(first, it.get("published")), db.now()))
        n += cur.rowcount
    return n


def run_once(con) -> dict:
    items = collect(con)
    stats = process(con, items)
    log.info("итог: %s", stats)
    return stats


def pending_events(con) -> list:
    return con.execute(
        """SELECT e.*, i.number, i.title, i.kind, i.key,
                  (i.watch=1 OR EXISTS(SELECT 1 FROM item_initiative l JOIN items it ON it.id=l.item_id
                                       WHERE l.initiative_id=i.id AND it.relevance>=3 AND it.is_raipon=0)) AS strong
           FROM events e JOIN initiatives i ON i.id=e.initiative_id
           WHERE e.notified=0 ORDER BY e.date, e.id""").fetchall()


def stage_label(code: str) -> str:
    return STAGES[code].label if code in STAGES else code
