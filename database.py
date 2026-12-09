import sqlite3
from contextlib import contextmanager
from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, roll TEXT COLLATE NOCASE UNIQUE NOT NULL,
 department TEXT NOT NULL, semester INTEGER NOT NULL CHECK(semester BETWEEN 1 AND 12), email TEXT NOT NULL, joined TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS student_profiles(
 student_id INTEGER PRIMARY KEY REFERENCES students ON DELETE CASCADE,
 program TEXT, section TEXT, academic_year TEXT, phone TEXT, birth_date TEXT,
 address TEXT, guardian_name TEXT, guardian_phone TEXT);
CREATE TABLE IF NOT EXISTS consent(id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students ON DELETE CASCADE,
 granted INTEGER NOT NULL CHECK(granted IN (0,1)), changed TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS consent_student ON consent(student_id,id);
CREATE TABLE IF NOT EXISTS attendance(id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students ON DELETE CASCADE,
 day TEXT NOT NULL, time TEXT NOT NULL, method TEXT NOT NULL CHECK(method IN ('Manual','Face scan')), UNIQUE(student_id,day));
CREATE INDEX IF NOT EXISTS attendance_day ON attendance(day);
"""


def db():
    if 'db' not in g:
        conn = sqlite3.connect(current_app.config['DATA_ROOT'] / 'instance' / 'attendance.sqlite', timeout=15,
                               isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        g.db = conn
    return g.db


@contextmanager
def write():
    # Serialize enrollment, training, recognition and corrections across requests.
    conn = db()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def close(_error=None):
    if 'db' in g:
        g.pop('db').close()
