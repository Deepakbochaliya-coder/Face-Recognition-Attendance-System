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
CREATE TABLE IF NOT EXISTS classes(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, start_time TEXT);
INSERT OR IGNORE INTO classes(id,name) VALUES(1,'General attendance');
"""


ATTENDANCE_SCHEMA = """CREATE TABLE IF NOT EXISTS attendance(
 id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students ON DELETE CASCADE,
 day TEXT NOT NULL, time TEXT NOT NULL, method TEXT NOT NULL CHECK(method IN ('Manual','Face scan')),
 class_id INTEGER NOT NULL DEFAULT 1 REFERENCES classes, arrival TEXT NOT NULL DEFAULT 'Unscheduled',
 UNIQUE(student_id,day,class_id))"""


def initialize():
    db().executescript(SCHEMA)
    with write() as conn:
        columns = {row['name'] for row in conn.execute('PRAGMA table_info(attendance)')}
        if columns and 'class_id' not in columns:
            conn.execute('ALTER TABLE attendance RENAME TO attendance_legacy')
            conn.execute(ATTENDANCE_SCHEMA)
            conn.execute('INSERT INTO attendance(id,student_id,day,time,method) '
                         'SELECT id,student_id,day,time,method FROM attendance_legacy')
            conn.execute('DROP TABLE attendance_legacy')
        else:
            conn.execute(ATTENDANCE_SCHEMA)
        conn.execute('CREATE INDEX IF NOT EXISTS attendance_day ON attendance(day)')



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
