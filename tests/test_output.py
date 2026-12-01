"""Обзоры, уведомления и команды бота на тех же данных (без сети и Telegram)."""
from datetime import date, datetime

from kmns2 import bot, config, db, digest, pipeline
from tests.test_pipeline import ITEMS


class FakeTG:
    def __init__(self):
        self.sent, self.docs = [], []

    def send(self, chat, text, html=True):
        self.sent.append((chat, text))

    def document(self, chat, name, content, caption=""):
        self.docs.append((chat, name, content))


def _db(con):
    pipeline.process(con, ITEMS, enrich=False)


def test_weekly_and_monthly():
    with db.connect(":memory:") as con:
        _db(con)
        summary, md = digest.weekly(con, today=date(2026, 11, 30))
        assert "557966-8" in md and "Отклонен" in md or "отклон" in md.lower()
        assert "RAIPON: Перепост" in md or "RAIPON:" in md
        assert "ё" not in md
        _, mm = digest.monthly(con, today=date(2026, 12, 1))
        assert "ноябрь 2026" in mm and "38674-9" in mm and "https://www.pnp.ru/a" in mm
        assert "ё" not in mm


def test_bootstrap_then_notify(monkeypatch):
    monkeypatch.setattr(config, "CHANNEL_ID", "@test")
    monkeypatch.setattr(bot, "quiet_now", lambda now=None: False)
    tg = FakeTG()
    with db.connect(":memory:") as con:
        _db(con)
        assert bot.bootstrap_if_needed(con, tg) is True
        assert len(tg.sent) == 1 and "v2 запущен" in tg.sent[0][1]
        assert not pipeline.pending_events(con)
        assert bot.bootstrap_if_needed(con, tg) is False
        today = datetime.now(config.TZ).date().isoformat()
        new = [{"source": "tg:duma_gov_ru", "ext_id": "duma_gov_ru/10", "url": "https://t.me/duma_gov_ru/10",
                "published": today, "title": "Госдума", "text": "Госдума приняла в первом чтении законопроект № 38674-9 о ЕТОР Арктической зоны."}]
        pipeline.process(con, new, enrich=False)
        # ЕТОР без упоминания КМНС: в обзоры, но не в канал
        assert bot.notify(con, tg) == 0 and not pipeline.pending_events(con)
        # после /watch этот же номер идет в канал
        bot.cmd_watch(con, "38674-9")
        pipeline.process(con, [{"source": "tg:duma_gov_ru", "ext_id": "duma_gov_ru/11", "url": "https://t.me/duma_gov_ru/11",
                                "published": today, "title": "Госдума", "text": "Госдума приняла во втором чтении законопроект № 38674-9."}], enrich=False)
        assert bot.notify(con, tg) == 1 and "38674-9" in tg.sent[-1][1]
        # 557966-8 прямо про КМНС: в канал
        new2 = [{"source": "tg:sovfedinfo", "ext_id": "sf/1", "url": "https://t.me/sovfedinfo/1", "published": today,
                 "title": "СФ", "text": "Законопроект № 557966-8 о правах коренных малочисленных народов отозван."}]
        pipeline.process(con, new2, enrich=False)
        assert bot.notify(con, tg) == 1


def test_commands():
    with db.connect(":memory:") as con:
        _db(con)
        s = bot.cmd_status(con, "557966-8")
        assert "557966-8" in s and "#1" in s
        assert "Реакция #1" in bot.cmd_mark(con, "1 position")
        assert con.execute("SELECT verified, rtype FROM reactions").fetchone()[:] == (1, "position")
        assert "Отслеживаю" in bot.cmd_watch(con, "№ 12345-9")
        assert "12345-9" in db.watch_numbers(con)
        assert "Не нашла" in bot.cmd_status(con, "1-1")
