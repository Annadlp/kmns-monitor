"""SQLite-хранилище: материалы, инициативы, события статуса, реакции RAIPON."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from . import config
from .textutil import STAGES

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY,
  source TEXT NOT NULL, ext_id TEXT NOT NULL,
  url TEXT, title TEXT, text TEXT, published TEXT, fetched TEXT,
  relevance INTEGER DEFAULT 0, reason TEXT, is_raipon INTEGER DEFAULT 0,
  UNIQUE(source, ext_id));
CREATE TABLE IF NOT EXISTS initiatives(
  id INTEGER PRIMARY KEY,
  key TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, number TEXT, title TEXT,
  sphere TEXT DEFAULT 'other', status TEXT, status_date TEXT,
  first_seen TEXT, updated TEXT, watch INTEGER DEFAULT 0, note TEXT);
CREATE TABLE IF NOT EXISTS item_initiative(
  item_id INTEGER, initiative_id INTEGER, PRIMARY KEY(item_id, initiative_id));
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY,
  initiative_id INTEGER NOT NULL, stage TEXT NOT NULL, date TEXT,
  item_id INTEGER, source TEXT, url TEXT, snippet TEXT, created TEXT,
  notified INTEGER DEFAULT 0,
  UNIQUE(initiative_id, stage));
CREATE TABLE IF NOT EXISTS event_mentions(event_id INTEGER, item_id INTEGER, PRIMARY KEY(event_id, item_id));
CREATE TABLE IF NOT EXISTS reactions(
  id INTEGER PRIMARY KEY,
  item_id INTEGER NOT NULL, initiative_id INTEGER, rtype TEXT, auto INTEGER DEFAULT 1,
  verified INTEGER DEFAULT 0, lag_days REAL, created TEXT,
  UNIQUE(item_id, initiative_id));
CREATE TABLE IF NOT EXISTS source_health(source TEXT PRIMARY KEY, last_ok TEXT, last_fail TEXT, last_error TEXT, last_count INTEGER);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS ix_events_date ON events(date);
CREATE INDEX IF NOT EXISTS ix_items_pub ON items(published);
"""


def now() -> str:
    return datetime.now(config.TZ).isoformat(timespec="seconds")


@contextmanager
def connect(path=None):
    p = path or config.DB_PATH
    if str(p) != ":memory:":
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    try:
        yield con
        con.commit()
    finally:
        con.close()


# ---------------------------------------------------------------- items
def upsert_item(con, it: dict) -> tuple[int, bool]:
    """Возвращает (id, is_new)."""
    row = con.execute("SELECT id FROM items WHERE source=? AND ext_id=?", (it["source"], it["ext_id"])).fetchone()
    if row:
        return row["id"], False
    cur = con.execute(
        "INSERT INTO items(source,ext_id,url,title,text,published,fetched,relevance,reason,is_raipon) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (it["source"], it["ext_id"], it.get("url"), it.get("title"), it.get("text"), it.get("published"), now(),
         it.get("relevance", 0), it.get("reason", ""), int(it.get("is_raipon", 0))))
    return cur.lastrowid, True


# ---------------------------------------------------------------- initiatives
def get_or_create_initiative(con, key: str, kind: str, number: str, title: str, sphere: str) -> tuple[int, bool]:
    row = con.execute("SELECT id, title, sphere FROM initiatives WHERE key=?", (key,)).fetchone()
    if row:
        if sphere != "other" and row["sphere"] == "other":
            con.execute("UPDATE initiatives SET sphere=? WHERE id=?", (sphere, row["id"]))
        if title and (not row["title"] or (title.startswith("«") and not row["title"].startswith("«"))):
            con.execute("UPDATE initiatives SET title=? WHERE id=?", (title, row["id"]))
        return row["id"], False
    cur = con.execute(
        "INSERT INTO initiatives(key,kind,number,title,sphere,first_seen,updated) VALUES(?,?,?,?,?,?,?)",
        (key, kind, number, title, sphere, now(), now()))
    return cur.lastrowid, True


def link(con, item_id: int, initiative_id: int):
    con.execute("INSERT OR IGNORE INTO item_initiative VALUES(?,?)", (item_id, initiative_id))


def add_event(con, initiative_id: int, stage: str, date: str, item: dict, item_id: int, snippet: str) -> bool:
    """True, если событие новое для этой инициативы."""
    row = con.execute("SELECT id, date FROM events WHERE initiative_id=? AND stage=?", (initiative_id, stage)).fetchone()
    if row:
        con.execute("INSERT OR IGNORE INTO event_mentions VALUES(?,?)", (row["id"], item_id))
        if date and (not row["date"] or date < row["date"]):        # самая ранняя дата из источников
            con.execute("UPDATE events SET date=? WHERE id=?", (date, row["id"]))
        return False
    cur = con.execute(
        "INSERT INTO events(initiative_id,stage,date,item_id,source,url,snippet,created) VALUES(?,?,?,?,?,?,?,?)",
        (initiative_id, stage, date, item_id, item["source"], item.get("url"), snippet[:600], now()))
    con.execute("INSERT OR IGNORE INTO event_mentions VALUES(?,?)", (cur.lastrowid, item_id))
    refresh_status(con, initiative_id)
    return True


def refresh_status(con, initiative_id: int):
    evs = con.execute("SELECT stage, date FROM events WHERE initiative_id=?", (initiative_id,)).fetchall()
    if not evs:
        return
    terminal = [e for e in evs if e["stage"] in ("rejected", "withdrawn", "signed", "act_adopted")]
    pool = terminal or evs
    best = max(pool, key=lambda e: (STAGES[e["stage"]].rank, e["date"] or ""))
    con.execute("UPDATE initiatives SET status=?, status_date=?, updated=? WHERE id=?",
                (best["stage"], best["date"], now(), initiative_id))


def watch_numbers(con) -> set[str]:
    return {r["number"] for r in con.execute("SELECT number FROM initiatives WHERE watch=1 AND kind='bill'")}


# ---------------------------------------------------------------- meta / health
def meta_get(con, key, default=None):
    r = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def meta_set(con, key, value):
    con.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value, ensure_ascii=False)))


def health(con, source: str, ok: bool, count: int = 0, error: str = ""):
    if ok:
        con.execute("INSERT INTO source_health(source,last_ok,last_count) VALUES(?,?,?) "
                    "ON CONFLICT(source) DO UPDATE SET last_ok=excluded.last_ok, last_count=excluded.last_count",
                    (source, now(), count))
    else:
        con.execute("INSERT INTO source_health(source,last_fail,last_error) VALUES(?,?,?) "
                    "ON CONFLICT(source) DO UPDATE SET last_fail=excluded.last_fail, last_error=excluded.last_error",
                    (source, now(), error[:300]))
