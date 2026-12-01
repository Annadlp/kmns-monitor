"""Мониторинг публичных реакций RAIPON на законодательные инициативы.

Методика (публикуется вместе с отчетами):
  * Учитываются только публичные материалы RAIPON: сайт raipon.info и указанные Telegram-каналы.
  * Реакция привязывается к инициативе, если в материале есть номер законопроекта/акта
    или совпадает не менее половины значимых слов названия инициативы.
  * Тип реакции размечается автоматически по формулировкам и может быть исправлен вручную
    (командой /mark); в отчете видно, какая разметка проверена человеком.
  * Скорость реакции: дни от первого события по инициативе в базе до публикации RAIPON.
  * Отсутствие публичной реакции не доказывает отсутствия работы, оно фиксируется именно как
    «публичной реакции не найдено».
"""
from __future__ import annotations

import re
from datetime import date, datetime

TYPES = {
    "initiative": "Собственная инициатива (организовали обсуждение, внесли предложение)",
    "position": "Позиция / замечания / обращение",
    "participation": "Участие в консультациях, слушаниях, рабочих группах",
    "repost": "Информирование (пересказ официального сообщения)",
}

_RULES = [
    ("initiative", r"по\s+инициативе\s+(?:ассоциации|raipon|аборигенов)|ассоциаци\w+\s+(?:инициировал|организовал|провел|выступил\w*\s+с\s+инициатив)|(?:организовал|провел)\w*\s+(?:круглый\s+стол|семинар|обсуждени|консультаци)"),
    ("position", r"ассоциаци\w+\s+(?:считает|предлагает|выступает|настаивает|не\s+поддерживает|поддерживает|направил\w*\s+(?:предложени|замечани|письм|обращени))|позици\w+\s+ассоциаци|замечани\w+\s+(?:и\s+предложени\w+\s+)?(?:к|по)\s+(?:законопроект|проект)|обращени\w+\s+(?:к|в)\s+"),
    ("participation", r"(?:принял\w*|приняли)\s+участие|участ\w+\s+в\s+(?:заседани|совещани|слушани|работе|круглом|обсуждени|рабоч)|рабоч\w+\s+групп|парламентск\w+\s+слушани|выступил\w*\s+на\s+(?:заседании|совещании|слушаниях)"),
]


def classify(text: str) -> str:
    t = (text or "").lower().replace("ё", "е")
    for code, pat in _RULES:
        if re.search(pat, t):
            return code
    return "repost"


_STOP = set("о об в во на по и или для от до из к ко с со при а также федерального закона федеральный закон "
            "внесении изменений изменения статью статьи российской федерации рф части проект законопроект".split())


def stems(text: str) -> set[str]:
    words = re.findall(r"[а-яa-z]{4,}", (text or "").lower().replace("ё", "е"))
    return {w[:6] for w in words if w not in _STOP}


def title_match(initiative_title: str, text: str) -> bool:
    a, b = stems(initiative_title), stems(text)
    return len(a) >= 3 and len(a & b) / len(a) >= 0.5


def lag_days(first_event: str | None, published: str | None) -> float | None:
    if not first_event or not published:
        return None
    try:
        a = date.fromisoformat(first_event[:10])
        b = date.fromisoformat(published[:10])
    except ValueError:
        return None
    return float((b - a).days)


def report(con, since: str | None = None) -> str:
    """Текстовый отчет: по каждой инициативе с событиями за период - была ли реакция RAIPON и какая."""
    where = "WHERE e.date >= ?" if since else ""
    args = (since,) if since else ()
    inits = con.execute(
        f"""SELECT i.id, i.key, i.number, i.title, i.status, MIN(e.date) AS first
            FROM initiatives i JOIN events e ON e.initiative_id=i.id {where}
            GROUP BY i.id ORDER BY first""", args).fetchall()
    lines = ["RAIPON: публичные реакции на законодательные инициативы",
             f"Период: с {since or 'начала наблюдений'} · сформировано {datetime.now():%d.%m.%Y}", ""]
    counts = {k: 0 for k in TYPES} | {"none": 0}
    lags = []
    for i in inits:
        rs = con.execute(
            """SELECT r.rtype, r.verified, r.lag_days, it.url, it.title, it.published FROM reactions r
               JOIN items it ON it.id=r.item_id WHERE r.initiative_id=? ORDER BY it.published""", (i["id"],)).fetchall()
        name = f"№ {i['number']}" if i["number"] else i["key"]
        lines.append(f"• {name} {i['title'] or ''}".strip())
        if not rs:
            counts["none"] += 1
            lines.append("  публичной реакции не найдено")
        for r in rs:
            counts[r["rtype"]] = counts.get(r["rtype"], 0) + 1
            if r["lag_days"] is not None:
                lags.append(r["lag_days"])
            mark = "проверено" if r["verified"] else "авто"
            lag = f", через {int(r['lag_days'])} дн." if r["lag_days"] is not None else ""
            lines.append(f"  {TYPES.get(r['rtype'], r['rtype'])} [{mark}]{lag}: {r['url']}")
        lines.append("")
    total = len(inits)
    lines.append("ИТОГО")
    lines.append(f"Инициатив с событиями: {total}; без публичной реакции: {counts['none']}")
    for k, v in TYPES.items():
        lines.append(f"{v}: {counts.get(k, 0)}")
    if lags:
        lags.sort()
        lines.append(f"Медианная задержка реакции: {lags[len(lags) // 2]:.0f} дн.")
    lines += ["", "Методика: учитываются только публичные материалы RAIPON (сайт, Telegram). "
              "Отсутствие публичной реакции не означает отсутствия работы."]
    return "\n".join(lines)
