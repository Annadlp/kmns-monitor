"""python -m kmns2 run | once | selftest | digest week|month [--print] | raipon | watch <номер>"""
from __future__ import annotations

import argparse
import logging
import sys

from . import __version__, bot, config, db, digest, pipeline
from .raipon import report as raipon_report


def selftest() -> int:
    """Проверка всех источников с сервера: сколько материалов отдает каждый. Ничего не пишет в базу и в Telegram."""
    print(f"KMNS-Monitor {__version__} · RU_DIRECT={'да' if config.RU_DIRECT else 'нет'}\n")
    bad = 0
    with db.connect(":memory:") as con:
        for name, fn in pipeline.collectors(con):
            try:
                items = fn()
                stats = pipeline.process(con, items, enrich=False)
                print(f"  OK    {name:28} материалов: {len(items):4}  релевантных: {stats['relevant']:3}")
            except Exception as e:  # noqa: BLE001
                bad += 1
                print(f"  СБОЙ  {name:28} {type(e).__name__}: {str(e)[:90]}")
        n = con.execute("SELECT COUNT(*) FROM initiatives").fetchone()[0]
        print(f"\nИнициатив распознано в пробном прогоне: {n}")
    if config.BOT_TOKEN:
        try:
            me = bot.Telegram(config.BOT_TOKEN).call("getMe")
            print(f"Telegram: бот @{me['username']} отвечает")
        except Exception as e:  # noqa: BLE001
            bad += 1
            print(f"Telegram: СБОЙ {e}")
    else:
        print("Telegram: токен не задан (KMNS_BOT_TOKEN)")
    print(f"\nНедоступных источников: {bad}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kmns2")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="бот + планировщик (для systemd)")
    sub.add_parser("once", help="один сбор без отправки")
    sub.add_parser("selftest", help="проверить источники")
    d = sub.add_parser("digest")
    d.add_argument("kind", choices=["week", "month"])
    d.add_argument("--print", action="store_true", help="вывести в консоль, а не в Telegram")
    sub.add_parser("raipon")
    w = sub.add_parser("watch")
    w.add_argument("number")
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if a.cmd == "run":
        bot.run_forever()
    elif a.cmd == "selftest":
        return selftest()
    with db.connect() as con:
        if a.cmd == "once":
            print(pipeline.run_once(con))
        elif a.cmd == "digest":
            if a.print:
                print((digest.weekly if a.kind == "week" else digest.monthly)(con)[1])
            else:
                (bot.send_weekly if a.kind == "week" else bot.send_monthly)(con, bot.Telegram(config.BOT_TOKEN))
        elif a.cmd == "raipon":
            print(raipon_report(con))
        elif a.cmd == "watch":
            print(bot.cmd_watch(con, a.number))
    return 0


if __name__ == "__main__":
    sys.exit(main())
