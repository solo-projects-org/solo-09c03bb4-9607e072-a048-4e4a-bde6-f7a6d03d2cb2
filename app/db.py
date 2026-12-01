import os
import sqlite3

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    ticket_no  TEXT PRIMARY KEY,
    weight_kg  INTEGER NOT NULL CHECK (weight_kg >= 0)
);

CREATE TABLE IF NOT EXISTS handovers (
    handover_no            TEXT PRIMARY KEY,
    sender_gross_ticket    TEXT NOT NULL REFERENCES tickets (ticket_no),
    sender_tare_ticket     TEXT NOT NULL REFERENCES tickets (ticket_no),
    receiver_gross_ticket  TEXT NOT NULL REFERENCES tickets (ticket_no),
    receiver_tare_ticket   TEXT NOT NULL REFERENCES tickets (ticket_no),
    created_at             TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS corrections (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_no      TEXT NOT NULL,
    old_weight_kg  INTEGER NOT NULL,
    new_weight_kg  INTEGER NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('applied', 'rejected')),
    reason         TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""


def get_db():
    if 'db' not in g:
        path = current_app.config['DATABASE']
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        g.db = conn
    return g.db


def close_db(exception=None):
    conn = g.pop('db', None)
    if conn is not None:
        conn.close()


def init_db():
    conn = get_db()
    conn.executescript(SCHEMA)
    conn.commit()


def init_app(app):
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()


def load_tickets(conn):
    """返回 {磅单号: 当前重量(整数公斤)}。"""
    rows = conn.execute('SELECT ticket_no, weight_kg FROM tickets').fetchall()
    return {row['ticket_no']: row['weight_kg'] for row in rows}


def load_handovers(conn):
    """返回交接单 dict 列表（含四个磅单号字段），按交接号排序。"""
    rows = conn.execute(
        'SELECT handover_no, sender_gross_ticket, sender_tare_ticket,'
        '       receiver_gross_ticket, receiver_tare_ticket, created_at'
        ' FROM handovers ORDER BY handover_no'
    ).fetchall()
    return [dict(row) for row in rows]
