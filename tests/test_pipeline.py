"""Сквозной тест на реальных формулировках ноября 2026 (без сети)."""
from kmns2 import db, pipeline, raipon
from kmns2.textutil import STAGES

ITEMS = [
    {"source": "pnp.ru", "ext_id": "1", "url": "https://www.pnp.ru/a", "published": "2026-11-19T10:00:00+03:00",
     "title": "Правительство внесло в Госдуму пакет законопроектов о ЕТОР",
     "text": "Законопроекты № 38673-9, № 38674-9 и № 38693-9 поступили на рассмотрение Госдумы 19 ноября 2026 года. "
             "Они направлены на создание режима Единой территории опережающего развития Арктической зоны."},
    {"source": "tass.ru", "ext_id": "2", "url": "https://tass.ru/b", "published": "2026-11-24T12:00:00+03:00",
     "title": "Комитет ГД концептуально одобрил законопроект о создании ЕТОР",
     "text": "Комитет Госдумы по развитию Арктики и Дальнего Востока концептуально поддержал пакет законопроектов. "
             "Законопроект № 38674-9 будет рассмотрен в первом чтении."},
    {"source": "tg:duma_gov_ru", "ext_id": "duma_gov_ru/9", "url": "https://t.me/duma_gov_ru/9", "published": "2026-11-26T15:00:00+03:00",
     "title": "Госдума: отклонен законопроект", "text": "Госдума отклонила законопроект № 557966-8 «О внесении изменений в Федеральный закон "
             "\"О гарантиях прав коренных малочисленных народов Российской Федерации\"» (о формировании системы региональных советов)."},
    {"source": "news", "ext_id": "3", "url": "https://x/c", "published": "2026-11-27", "title": "Маркетплейсы", "text": "Госдума приняла закон о маркетплейсах в первом чтении."},
    {"source": "raipon.info", "ext_id": "https://raipon.info/n1", "url": "https://raipon.info/n1", "published": "2026-11-28", "is_raipon": 1,
     "title": "RAIPON: Государственная Дума рассмотрела законопроект № 557966-8",
     "text": "Государственная Дума отклонила законопроект № 557966-8 о советах представителей коренных малочисленных народов."},
    {"source": "pravo.gov.ru", "ext_id": "p1", "url": "http://publication.pravo.gov.ru/document/1", "published": "2026-11-14", "official_act": 1,
     "title": "Правительство: Распоряжение Правительства РФ от 12.11.2026 № 3346-р", "text": "Распоряжение Правительства Российской Федерации от 12 ноября 2026 года № 3346-р о перечне грузов северного завоза в районы Крайнего Севера"},
]

def test_end_to_end():
    with db.connect(":memory:") as con:
        st = pipeline.process(con, ITEMS, enrich=False)
        assert st["new_items"] == 6 and st["relevant"] == 5
        rows = {r["key"]: r for r in con.execute("SELECT * FROM initiatives")}
        assert {"bill:38673-9", "bill:38674-9", "bill:38693-9", "bill:557966-8"} <= set(rows)
        assert rows["bill:557966-8"]["status"] == "rejected"
        assert rows["bill:557966-8"]["title"].startswith("«О внесении изменений")
        assert rows["bill:38674-9"]["status"] == "committee_support"
        assert rows["bill:38673-9"]["status"] == "introduced"
        act = [k for k in rows if k.startswith("act:распоряжение")]
        assert act and rows[act[0]]["status"] == "act_adopted"
        r = con.execute("SELECT * FROM reactions").fetchall()
        assert len(r) == 1 and r[0]["rtype"] == "repost" and r[0]["lag_days"] == 2.0
        # повторный прогон тех же материалов ничего не добавляет
        st2 = pipeline.process(con, ITEMS, enrich=False)
        assert st2["new_items"] == 0 and st2["new_events"] == 0
        assert "публичной реакции не найдено" in raipon.report(con)

def test_raipon_classify():
    assert raipon.classify("Представители Ассоциации приняли участие в заседании рабочей группы") == "participation"
    assert raipon.classify("Ассоциация направила замечания и предложения к законопроекту") == "position"
    assert raipon.classify("По инициативе Ассоциации проведен круглый стол") == "initiative"
    assert raipon.classify("Государственная Дума приняла законопроект") == "repost"
