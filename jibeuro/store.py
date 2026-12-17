"""저장소 (SQLite). 표준 라이브러리 sqlite3 만 쓰므로 설치가 필요 없습니다.

테이블
  applications(id PK, data JSON, created_at)   근로자 신청
  boardings(application_id PK, at)              탑승 확인
  kv(key PK, value JSON)                        게시된 운행안(published), 알림 기록(notifications), 번호(seq), 운영자 설정(settings),
                                                사용자(users)·로그인(sessions)·취소 기록(cancellations)·운영 시각(clock)·
                                                웹 푸시 키와 구독(push)
운영 확장 시 같은 함수(load/save)를 PostgreSQL 로 구현하면 됩니다.
경로: 환경변수 JIBEURO_DB (기본 data/runtime/jibeuro.sqlite3)
"""
import json
import os
import sqlite3

from .reference import ROOT

DB_PATH = os.environ.get("JIBEURO_DB", os.path.join(ROOT, "data", "runtime", "jibeuro.sqlite3"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (id TEXT PRIMARY KEY, data TEXT NOT NULL, created_at TEXT);
CREATE TABLE IF NOT EXISTS boardings (application_id TEXT PRIMARY KEY, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
"""


def _conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.executescript(SCHEMA)
    return c


def empty():
    return {"applications": [], "published": None, "boardings": {}, "notifications": [], "seq": 0, "settings": {},
            "users": {}, "sessions": {}, "cancellations": [], "clock": None, "live": {}, "push": {}}


def load() -> dict:
    with _conn() as c:
        st = empty()
        st["applications"] = [json.loads(r[0]) for r in c.execute("SELECT data FROM applications ORDER BY created_at, id")]
        st["boardings"] = {a: t for a, t in c.execute("SELECT application_id, at FROM boardings")}
        for k, v in c.execute("SELECT key, value FROM kv"):
            st[k] = json.loads(v)
        return st


def save(st: dict) -> None:
    with _conn() as c:
        c.execute("DELETE FROM applications")
        c.executemany("INSERT INTO applications(id, data, created_at) VALUES (?,?,?)",
                      [(a["id"], json.dumps(a, ensure_ascii=False), a.get("created_at", "")) for a in st["applications"]])
        c.execute("DELETE FROM boardings")
        c.executemany("INSERT INTO boardings VALUES (?,?)", list(st["boardings"].items()))
        for k in ("published", "notifications", "seq", "settings", "users", "sessions", "cancellations", "clock", "live", "push", "misses"):
            c.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?,?)", (k, json.dumps(st.get(k), ensure_ascii=False)))
