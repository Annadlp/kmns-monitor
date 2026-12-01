"""Telegram: отправка, long polling, команды и планировщик в одном процессе."""
from __future__ import annotations

import io
import logging
import time
from datetime import datetime, timedelta

import requests

from . import config, db, digest, pipeline
from .raipon import TYPES as RTYPES, report as raipon_report
from .textutil import STAGES

log = logging.getLogger("kmns.bot")
API = "https://api.telegram.org/bot{token}/{method}"


class Telegram:
    def __init__(self, token: str):
        self.token = token
        self.s = requests.Session()

    def call(self, method: str, timeout: int = 40, files=None, **params):
        url = API.format(token=self.token, method=method)
        r = self.s.post(url, data=params, files=files, timeout=timeout)
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"{method}: {data.get('description')}")
        return data["result"]

    def send(self, chat_id, text: str, html: bool = True):
        for chunk in _chunks(text, 4000):
            params = {"chat_id": chat_id, "text": chunk, "disable_web_page_preview": "true"}
            if html:
                params["parse_mode"] = "HTML"
            self.call("sendMessage", **params)
            time.sleep(0.5)

    def document(self, chat_id, name: str, content: str, caption: str = ""):
        self.call("sendDocument", chat_id=chat_id, caption=caption[:1000], parse_mode="HTML",
                  files={"document": (name, io.BytesIO(content.encode("utf-8")), "text/markdown")}, timeout=60)


def _chunks(text: str, n: int):
    buf = ""
    for line in text.split("\n"):
        if len(buf) + len(line) + 1 > n and buf:
            yield buf
            buf = ""
        buf += line + "\n"
    if buf.strip():
        yield buf


# ---------------------------------------------------------------- уведомления
def quiet_now(now: datetime | None = None) -> bool:
    h = (now or datetime.now(config.TZ)).hour
    a, b = config.QUIET_HOURS
    return a <= h < b


def bootstrap_if_needed(con, tg: Telegram | None):
    """Первый запуск: все найденное считается историей, в канал уходит одно сводное сообщение, а не поток."""
    if db.meta_get(con, "bootstrapped"):
        return False
    n = con.execute("SELECT COUNT(*) FROM events WHERE notified=0").fetchone()[0]
    k = con.execute("SELECT COUNT(*) FROM initiatives").fetchone()[0]
    con.execute("UPDATE events SET notified=1")
    db.meta_set(con, "bootstrapped", db.now())
    if tg and config.CHANNEL_ID:
        tg.send(config.CHANNEL_ID, f"🟢 <b>KMNS-Monitor v2 запущен.</b>\nВ базе {k} инициатив и {n} событий "
                                   f"из истории. Дальше сюда приходят только новые изменения статусов.")
    return True


def notify(con, tg: Telegram):
    if quiet_now() or not config.CHANNEL_ID:
        return 0
    evs = pipeline.pending_events(con)
    # события старше 30 дней, найденные задним числом, не шлем в канал (они видны в обзорах)
    cutoff = (datetime.now(config.TZ).date() - timedelta(days=30)).isoformat()
    # в канал: только прямо про КМНС или номера из /watch; отраслевые находки идут только в обзоры
    fresh = [e for e in evs if e["strong"] and (e["date"] or "9999") >= cutoff]
    for i in range(0, len(fresh), 8):
        tg.send(config.CHANNEL_ID, digest.events_message(fresh[i:i + 8]))
    con.executemany("UPDATE events SET notified=1 WHERE id=?", [(e["id"],) for e in evs])
    return len(fresh)


def send_weekly(con, tg: Telegram):
    summary, md = digest.weekly(con)
    tg.document(config.ADMIN_ID, f"kmns-week-{datetime.now(config.TZ):%Y-%m-%d}.md", md, summary)


def send_monthly(con, tg: Telegram):
    summary, md = digest.monthly(con)
    tg.document(config.ADMIN_ID, f"kmns-arctida-{datetime.now(config.TZ):%Y-%m}.md", md, summary)
    rep = raipon_report(con, since=(datetime.now(config.TZ).date().replace(day=1) - timedelta(days=1)).replace(day=1).isoformat())
    tg.document(config.ADMIN_ID, f"raipon-{datetime.now(config.TZ):%Y-%m}.md", rep, "RAIPON: реакции за месяц")


# ---------------------------------------------------------------- команды (только от ADMIN_ID)
HELP = """<b>KMNS-Monitor v2</b>
/status 557966-8 — карточка инициативы
/watch 557966-8 — отслеживать номер (даже без слов о КМНС)
/unwatch 557966-8
/initiatives — инициативы с событиями за 30 дней
/raipon — отчет о реакциях RAIPON за 90 дней
/mark 123 position — исправить тип реакции (initiative, position, participation, repost, none)
/digest week | month — обзор сейчас
/check — внеочередной сбор
/health — состояние источников"""


def _find(con, arg: str):
    arg = arg.strip().lstrip("№").strip()
    return con.execute("SELECT * FROM initiatives WHERE number=? OR key=? OR CAST(id AS TEXT)=?", (arg, arg, arg)).fetchone()


def cmd_status(con, arg):
    i = _find(con, arg)
    if not i:
        return f"Не нашла «{arg}» в базе. Можно добавить: /watch {arg}"
    lines = [f"<b>{digest._esc(digest._name(i))}</b> {digest._esc(digest._title(i))}",
             f"Сфера: {i['sphere']} · статус: <b>{pipeline.stage_label(i['status']) if i['status'] else 'не определен'}</b>"
             f" ({digest._d(i['status_date'])})", ""]
    for e in digest._events(con, i["id"]):
        lines.append(f"{digest.ICON.get(e['stage'], '•')} {digest._d(e['date'])} {STAGES[e['stage']].label} — "
                     f'<a href="{digest._esc(e["url"])}">{digest._esc(e["source"])}</a>')
    rs = con.execute("""SELECT r.id, r.rtype, r.verified, it.url, it.published FROM reactions r JOIN items it ON it.id=r.item_id
                        WHERE r.initiative_id=? ORDER BY it.published""", (i["id"],)).fetchall()
    lines.append("")
    lines.append("RAIPON: " + ("нет публичной реакции" if not rs else ""))
    for r in rs:
        lines.append(f"  #{r['id']} {RTYPES.get(r['rtype'], r['rtype'])} {'✔' if r['verified'] else '(авто)'} "
                     f"{digest._d(r['published'])} <a href=\"{digest._esc(r['url'])}\">ссылка</a>")
    if i["kind"] == "bill":
        lines.append(f"\nhttps://sozd.duma.gov.ru/bill/{i['number']}")
    return "\n".join(lines)


def cmd_watch(con, arg, on=True):
    num = arg.strip().lstrip("№").strip()
    if not num:
        return "Укажи номер: /watch 557966-8"
    iid, _ = db.get_or_create_initiative(con, f"bill:{num}", "bill", num, "", "other")
    con.execute("UPDATE initiatives SET watch=? WHERE id=?", (1 if on else 0, iid))
    return f"{'Отслеживаю' if on else 'Больше не отслеживаю'} № {num}."


def cmd_initiatives(con):
    since = (datetime.now(config.TZ).date() - timedelta(days=30)).isoformat()
    rows = digest._period_initiatives(con, since)
    if not rows:
        return "За 30 дней событий нет."
    out = [f"<b>Инициативы с событиями за 30 дней ({len(rows)})</b>"]
    for i in rows[:60]:
        out.append(f"• {digest._esc(digest._name(i))} — {pipeline.stage_label(i['status']) if i['status'] else '?'} "
                   f"({digest._d(i['status_date'])})")
    return "\n".join(out)


def cmd_mark(con, arg):
    parts = arg.split()
    if len(parts) != 2 or not parts[0].isdigit() or (parts[1] not in RTYPES and parts[1] != "none"):
        return "Формат: /mark 123 position (типы: " + ", ".join(RTYPES) + ", none)"
    rid, t = int(parts[0]), parts[1]
    if t == "none":
        con.execute("DELETE FROM reactions WHERE id=?", (rid,))
        return f"Реакция #{rid} удалена (не относится к инициативе)."
    con.execute("UPDATE reactions SET rtype=?, verified=1, auto=0 WHERE id=?", (t, rid))
    return f"Реакция #{rid}: {RTYPES[t]}, отмечено как проверенное."


def cmd_health(con):
    rows = digest._health(con)
    if not rows:
        return "Источники еще не опрашивались."
    out = ["<b>Источники</b>"]
    for h in rows:
        ok = h["last_ok"] and (not h["last_fail"] or h["last_ok"] >= h["last_fail"])
        out.append(f"{'✅' if ok else '⚠️'} {h['source']}: {h['last_count'] or 0} · "
                   f"{(h['last_ok'] or '—')[:16]}{'' if ok else ' · ' + digest._esc((h['last_error'] or '')[:80])}")
    return "\n".join(out)


def handle(con, tg: Telegram, msg: dict):
    if str(msg.get("chat", {}).get("id")) != str(config.ADMIN_ID):
        return
    text = (msg.get("text") or "").strip()
    cmd, _, arg = text.partition(" ")
    cmd = cmd.split("@")[0].lower()
    chat = config.ADMIN_ID
    if cmd in ("/start", "/help"):
        tg.send(chat, HELP)
    elif cmd == "/status":
        tg.send(chat, cmd_status(con, arg))
    elif cmd == "/watch":
        tg.send(chat, cmd_watch(con, arg))
    elif cmd == "/unwatch":
        tg.send(chat, cmd_watch(con, arg, on=False))
    elif cmd == "/initiatives":
        tg.send(chat, cmd_initiatives(con))
    elif cmd == "/raipon":
        since = (datetime.now(config.TZ).date() - timedelta(days=90)).isoformat()
        tg.document(chat, "raipon-90d.md", raipon_report(con, since), "RAIPON: реакции за 90 дней")
    elif cmd == "/mark":
        tg.send(chat, cmd_mark(con, arg))
    elif cmd == "/digest":
        (send_monthly if arg.strip().startswith("m") else send_weekly)(con, tg)
    elif cmd == "/check":
        tg.send(chat, "Собираю…")
        st = pipeline.run_once(con)
        n = notify(con, tg)
        tg.send(chat, f"Готово: новых материалов {st['new_items']}, релевантных {st['relevant']}, событий {st['new_events']}, отправлено в канал {n}.")
    elif cmd == "/health":
        tg.send(chat, cmd_health(con))


# ---------------------------------------------------------------- главный цикл
def _due_weekly(con, now: datetime) -> bool:
    day, h, m = config.WEEKLY_DIGEST
    if now.strftime("%a").lower()[:3] != day or (now.hour, now.minute) < (h, m):
        return False
    return db.meta_get(con, "weekly_sent") != now.date().isoformat()


def _due_monthly(con, now: datetime) -> bool:
    if now.day != config.MONTHLY_DIGEST_DAY or (now.hour, now.minute) < (9, 30):
        return False
    return db.meta_get(con, "monthly_sent") != now.strftime("%Y-%m")


def run_forever():
    if not config.BOT_TOKEN or not config.ADMIN_ID:
        raise SystemExit("Нужны KMNS_BOT_TOKEN и KMNS_ADMIN_ID (см. /etc/kmns-monitor.env)")
    tg = Telegram(config.BOT_TOKEN)
    offset = None
    next_check = time.monotonic()
    log.info("старт, интервал %s мин", config.CHECK_INTERVAL_MIN)
    while True:
        try:
            with db.connect() as con:
                if time.monotonic() >= next_check:
                    next_check = time.monotonic() + config.CHECK_INTERVAL_MIN * 60
                    pipeline.run_once(con)
                    if not bootstrap_if_needed(con, tg):
                        notify(con, tg)
                elif not quiet_now() and pipeline.pending_events(con):
                    notify(con, tg)          # события, накопленные за тихие часы
                now = datetime.now(config.TZ)
                if _due_weekly(con, now):
                    send_weekly(con, tg)
                    db.meta_set(con, "weekly_sent", now.date().isoformat())
                if _due_monthly(con, now):
                    send_monthly(con, tg)
                    db.meta_set(con, "monthly_sent", now.strftime("%Y-%m"))
            params = {"timeout": 50, "allowed_updates": '["message"]'}
            if offset:
                params["offset"] = offset
            for upd in tg.call("getUpdates", timeout=60, **params):
                offset = upd["update_id"] + 1
                if "message" in upd:
                    with db.connect() as con:
                        try:
                            handle(con, tg, upd["message"])
                        except Exception as e:  # noqa: BLE001
                            log.exception("команда")
                            tg.send(config.ADMIN_ID, f"Ошибка: {digest._esc(e)}")
        except requests.RequestException as e:
            log.warning("сеть: %s", e)
            time.sleep(15)
        except Exception:  # noqa: BLE001
            log.exception("цикл")
            time.sleep(30)
