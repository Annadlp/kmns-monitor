"""Разбор страниц источников на образцах их реальной разметки (без сети)."""
from kmns2 import db, pipeline
from kmns2.sources.official import parse_pravo_page

PRAVO_HTML = """<html><body><div class="documents-table">
<div class="documents-item"><div class="documents-item-name">
 <a href="/document/0001202611280012">Постановление Правительства Российской Федерации от 28.11.2026 № 1607</a>
 <div>О внесении изменений в постановление Правительства Российской Федерации от 18 апреля 2014 г. № 360</div></div>
 <div class="infoindocumentlist">Дата опубликования: 28.11.2026</div>
 <a href="/file/pdf?eoNumber=0001202611280012">Скачать PDF</a></div>
<div class="documents-item"><div class="documents-item-name">
 <a href="/document/0001202611270031">Распоряжение Правительства Российской Федерации от 26.11.2026 № 3410-р</a>
 <div>Об утверждении перечня мест традиционного проживания и традиционной хозяйственной деятельности коренных малочисленных народов Российской Федерации</div></div>
 <div class="infoindocumentlist">Дата опубликования: 27.11.2026</div></div>
<a href="/documents/block/government?index=2">Следующая</a>
</div></body></html>"""


def test_pravo_page():
    items = parse_pravo_page(PRAVO_HTML, "Правительство")
    assert len(items) == 2
    a, b = items
    assert a["url"] == "http://publication.pravo.gov.ru/document/0001202611280012"
    assert a["published"] == "2026-11-28" and "№ 360" in a["text"] and "Дата опубликования" not in a["text"]
    assert b["published"] == "2026-11-27" and "коренных малочисленных" in b["text"]


def test_pravo_to_initiative():
    with db.connect(":memory:") as con:
        st = pipeline.process(con, parse_pravo_page(PRAVO_HTML, "Правительство"), enrich=False)
        assert st["relevant"] == 1
        row = con.execute("SELECT * FROM initiatives").fetchone()
        assert "3410-р" in row["key"] and row["status"] == "act_adopted" and row["sphere"] == "status"
