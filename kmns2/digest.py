"""Уведомления о статусах, еженедельная справка (для Айваны) и ежемесячная фактическая основа (для «Арктиды»).

Обзоры содержат только факты: номер, название, событие, дата, ссылка, статус, реакция RAIPON.
Анализ и формулировки остаются за автором обзора."""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

from . import config
from .raipon import TYPES as RTYPES
from .textutil import SPHERE_LABELS, STAGES

ICON = {"introduced": "📥", "gov_review": "🏛", "committee_support": "✅", "committee_reject": "⛔", "scheduled": "🗓",
        "first_reading": "1️⃣", "second_reading": "2️⃣", "third_reading": "3️⃣", "sf_approved": "🏛", "signed": "🖋",
        "rejected": "❌", "withdrawn": "↩️", "act_adopted": "📜", "discussion": "💬"}


def _d(iso: str | None) -> str:
    if not iso:
        return "дата не указана"
    try:
        return date.fromisoformat(iso[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return iso


def _title(row) -> str:
    if row["kind"] != "bill":
        return ""
    return row["title"] or "(название уточнить по карточке)"


def _name(row) -> str:
    if row["kind"] == "bill":
        return f"Законопроект № {row['number']}"
    return row["title"] or row["key"]


def _esc(s) -> str:
    return html.escape(str(s or ""))


# ---------------------------------------------------------------- уведомление о новых событиях (HTML для Telegram)
def events_message(events) -> str:
    parts = [f"🔔 <b>KMNS-Monitor: изменения статуса ({len(events)})</b>"]
    for e in events:
        title = _title(e)
        parts.append(
            f"\n{ICON.get(e['stage'], '•')} <b>{_esc(_name(e))}</b> {_esc(title)[:220]}\n"
            f"{_esc(STAGES[e['stage']].label)} · {_d(e['date'])}\n"
            f'<a href="{_esc(e["url"])}">источник: {_esc(e["source"])}</a>')
    return "\n".join(parts)


# ---------------------------------------------------------------- данные для обзоров
def _period_initiatives(con, since: str):
    return con.execute(
        """SELECT i.*, MAX(e.date) AS last_date FROM initiatives i JOIN events e ON e.initiative_id=i.id
           WHERE e.date >= ? GROUP BY i.id ORDER BY i.sphere, last_date DESC""", (since,)).fetchall()


def _events(con, iid: int, since: str | None = None):
    q = "SELECT * FROM events WHERE initiative_id=?" + (" AND date >= ?" if since else "") + " ORDER BY date, id"
    return con.execute(q, (iid, since) if since else (iid,)).fetchall()


def _mentions(con, event_id: int):
    return con.execute("""SELECT it.source, it.url FROM event_mentions m JOIN items it ON it.id=m.item_id
                          WHERE m.event_id=? ORDER BY it.published""", (event_id,)).fetchall()


def _reactions(con, iid: int):
    return con.execute("""SELECT r.rtype, r.verified, r.lag_days, it.url, it.published FROM reactions r
                          JOIN items it ON it.id=r.item_id WHERE r.initiative_id=? ORDER BY it.published""", (iid,)).fetchall()


def _unlinked(con, since: str):
    return con.execute(
        """SELECT it.* FROM items it LEFT JOIN item_initiative l ON l.item_id=it.id
           WHERE l.item_id IS NULL AND it.relevance>=2 AND it.is_raipon=0 AND substr(COALESCE(NULLIF(it.published,''), it.fetched),1,10) >= ?
           ORDER BY it.published DESC LIMIT 40""", (since,)).fetchall()


def _health(con):
    return con.execute("SELECT * FROM source_health ORDER BY source").fetchall()


# ---------------------------------------------------------------- еженедельная справка (Markdown-файл + короткое сообщение)
def weekly(con, today: date | None = None) -> tuple[str, str]:
    today = today or datetime.now(config.TZ).date()
    since = (today - timedelta(days=7)).isoformat()
    inits = _period_initiatives(con, since)
    md = [f"# KMNS-Monitor: справка за неделю {_d(since)} – {_d(today.isoformat())}", ""]
    for sph in [*SPHERE_LABELS]:
        group = [i for i in inits if i["sphere"] == sph]
        if not group:
            continue
        md += [f"## {SPHERE_LABELS[sph]}", ""]
        for i in group:
            md.append(f"### {_name(i)} {_title(i)}".rstrip())
            md.append(f"Текущий статус: **{STAGES[i['status']].label if i['status'] in STAGES else 'не определен'}** ({_d(i['status_date'])})")
            for e in _events(con, i["id"], since):
                srcs = ", ".join(f"[{m['source']}]({m['url']})" for m in _mentions(con, e["id"]))
                md.append(f"- {_d(e['date'])} — {STAGES[e['stage']].label}. Источники: {srcs}")
            rs = _reactions(con, i["id"])
            md.append("- RAIPON: " + ("; ".join(f"{RTYPES.get(r['rtype'], r['rtype'])} ({_d(r['published'])}) {r['url']}" for r in rs)
                                       if rs else "публичной реакции не найдено"))
            if i["kind"] == "bill":
                md.append(f"- Карточка: https://sozd.duma.gov.ru/bill/{i['number']}")
            md.append("")
    un = _unlinked(con, since)
    if un:
        md += ["## Релевантные материалы без номера (проверить вручную)", ""]
        md += [f"- {_d(u['published'])} · {u['source']} · [{u['title'][:160]}]({u['url']})" for u in un]
        md.append("")
    bad = [h for h in _health(con) if h["last_fail"] and (not h["last_ok"] or h["last_fail"] > h["last_ok"])]
    md += ["## Состояние источников", ""]
    md += [f"- ⚠️ {h['source']}: недоступен с {h['last_fail'][:16]} ({h['last_error'] or ''})" for h in bad] or ["- все источники отвечают"]
    summary = (f"🗂 <b>Справка за неделю</b> ({_d(since)} – {_d(today.isoformat())})\n"
               f"Инициатив с изменениями: {len(inits)}\nБез номера (проверить): {len(un)}\n"
               f"Проблемных источников: {len(bad)}\nПодробно в файле ниже.")
    return summary, "\n".join(md)


# ---------------------------------------------------------------- ежемесячная основа для «Арктиды»
def monthly(con, today: date | None = None) -> tuple[str, str]:
    today = today or datetime.now(config.TZ).date()
    first_this = today.replace(day=1)
    start = (first_this - timedelta(days=1)).replace(day=1)
    since, until = start.isoformat(), first_this.isoformat()
    inits = [i for i in _period_initiatives(con, since)]
    months = "январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь".split()
    md = [f"# Законодательный мониторинг: фактическая основа, {months[start.month - 1]} {start.year}",
          "", "Только факты с датами и ссылками. Анализ и формулировки — автора обзора.", ""]
    for sph in [*SPHERE_LABELS]:
        group = [i for i in inits if i["sphere"] == sph]
        if not group:
            continue
        md += [f"## {SPHERE_LABELS[sph]}", ""]
        for i in group:
            evs = [e for e in _events(con, i["id"]) if since <= (e["date"] or "") < until]
            if not evs:
                continue
            md.append(f"### {_name(i)} {_title(i)}".rstrip())
            md.append(f"- Статус на конец месяца: {STAGES[i['status']].label if i['status'] in STAGES else '—'} ({_d(i['status_date'])})")
            md.append("- События месяца:")
            for e in evs:
                srcs = ", ".join(m["url"] for m in _mentions(con, e["id"]))
                md.append(f"  - {_d(e['date'])}: {STAGES[e['stage']].label} — {srcs}")
            hist = [e for e in _events(con, i["id"]) if (e["date"] or "") < since]
            if hist:
                md.append("- Ранее: " + "; ".join(f"{_d(e['date'])} {STAGES[e['stage']].label}" for e in hist))
            rs = _reactions(con, i["id"])
            md.append("- Публичная реакция RAIPON: " + ("; ".join(f"{RTYPES.get(r['rtype'])} ({_d(r['published'])})" for r in rs)
                                                       if rs else "не найдена"))
            if i["kind"] == "bill":
                md.append(f"- Официальная карточка: https://sozd.duma.gov.ru/bill/{i['number']}")
            md.append("")
    summary = f"📅 <b>Основа для ежемесячного обзора</b>: {months[start.month - 1]} {start.year}. Инициатив: {len(inits)}. Файл ниже."
    return summary, "\n".join(md)
