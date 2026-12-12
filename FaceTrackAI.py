"""FaceTrack AI · standalone edition (Python 3.12)
Run: python FaceTrackAI.py
Install dependencies once: python FaceTrackAI.py --install
Read-only demo: python FaceTrackAI.py --demo
Run the built-in tests: python FaceTrackAI.py --test
Private records persist in FaceTrack-data beside this file.
"""
import argparse
import base64
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zlib

# Editable application sources and frontend assets, grouped by their original filenames.
SOURCES = {
'services/roster_import.py': """import csv
from datetime import datetime
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile, BadZipFile
from xml.etree.ElementTree import ParseError

from openpyxl import load_workbook
from werkzeug.exceptions import BadRequest
from models.student import FIELDS, PROFILE_LIMITS


def parse_rows(rows):
    header = [str(v or '').strip().lower() for v in next(rows, ())]
    if len(set(header)) != len(header) or not set(FIELDS).issubset(header):
        raise BadRequest('Provide unique headers including ' + ', '.join(FIELDS) + '.')
    unknown = set(header) - set(FIELDS) - PROFILE_LIMITS.keys()
    if unknown:
        raise BadRequest('Unsupported column: ' + ', '.join(sorted(unknown)))
    entries = []
    for number, row in enumerate(rows, 2):
        values = ['' if v is None else v.date().isoformat() if isinstance(v,datetime) else str(v).strip() for v in row]
        if not any(values):
            continue
        if len(values) > len(header):
            raise BadRequest(f'Row {number}: more values than headers.')
        entries.append((number, dict(zip(header, values))))
        if len(entries) > 2000:
            raise BadRequest('Import up to 2,000 students per file.')
    if not entries:
        raise BadRequest('The file contains no students.')
    return entries


def read_roster(upload):
    if not upload:
        raise BadRequest('Choose a CSV or XLSX file.')
    data = upload.read()
    suffix = Path(upload.filename or '').suffix.lower()
    try:
        if suffix == '.csv':
            return parse_rows(csv.reader(StringIO(data.decode('utf-8-sig'),newline=''),strict=True))
        if suffix == '.xlsx':
            with ZipFile(BytesIO(data)) as archive:
                if sum(item.file_size for item in archive.infolist()) > 16*1024*1024:
                    raise BadRequest('Workbook is too large.')
            book = load_workbook(BytesIO(data),read_only=True,data_only=True)
            try:
                sheet = book.worksheets[0]
                if (sheet.max_row or 0)>10000 or (sheet.max_column or 0)>50:
                    raise BadRequest('Remove unused rows and columns before importing.')
                return parse_rows(sheet.values)
            finally:
                book.close()
    except (UnicodeError, csv.Error, BadZipFile, KeyError, ValueError, IndexError, ParseError, OSError):
        raise BadRequest('Unable to read this file. Use UTF-8 CSV or a valid XLSX workbook.')
    raise BadRequest('Choose a .csv or .xlsx file.')
""",
    "face_preview.py": '"""Show local face detections. Press Q in the preview window to stop."""\nimport sys\n\nimport cv2\n\n\ndef preview():\n    detector = cv2.CascadeClassifier(cv2.data.haarcascades + \'haarcascade_frontalface_default.xml\')\n    if detector.empty():\n        print(\'Could not load the OpenCV face detector.\', file=sys.stderr)\n        return 1\n    backend = cv2.CAP_AVFOUNDATION if sys.platform == \'darwin\' else cv2.CAP_ANY\n    camera = cv2.VideoCapture(0, backend)\n    window = \'Face Detection\'\n    try:\n        if not camera.isOpened():\n            print(\'Cannot open the camera. Check camera permissions and close other camera previews.\', file=sys.stderr)\n            return 1\n        while True:\n            success, frame = camera.read()\n            if not success:\n                print(\'Camera stopped providing frames.\', file=sys.stderr)\n                return 1\n            gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))\n            faces = detector.detectMultiScale(gray, scaleFactor=1.05, minNeighbors=3, minSize=(40, 40))\n            print(f\'Faces detected: {len(faces)}\', end=\'\\r\', flush=True)\n            for x, y, w, h in faces:\n                cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 0), 3)\n            cv2.imshow(window, frame)\n            if cv2.waitKey(1) & 0xFF in (ord(\'q\'), ord(\'Q\')) or cv2.getWindowProperty(window, cv2.WND_PROP_VISIBLE) < 1:\n                return 0\n    except cv2.error as error:\n        print(f\'OpenCV preview error: {error}\', file=sys.stderr)\n        return 1\n    finally:\n        camera.release()\n        cv2.destroyAllWindows()\n        print()\n\n\nif __name__ == \'__main__\':\n    raise SystemExit(preview())\n',
'app.py': """import hmac
import os
import secrets
import tempfile
from pathlib import Path
import click
from flask import Flask, abort, redirect, render_template, request, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from config import settings, valid_password
from database import initialize, close, db, write
from routes.api import api
from services.demo import seed


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.update(settings())
    app.config.update(overrides or {})
    if app.config['DEMO']:
        # Never open the real installation's database or biometric directories.
        app.extensions['demo_dir'] = tempfile.TemporaryDirectory(prefix='facetrack-demo-')
        app.config['DATA_ROOT'] = Path(app.extensions['demo_dir'].name)
    root = Path(app.config['DATA_ROOT'])
    app.config['DATA_ROOT'] = root
    for name in ['instance','dataset','trained_models']:
        path = root / name
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.chmod(0o700)
    secret = root/'instance'/'secret'
    if not secret.exists():
        # Publish only a fully written secret, even on concurrent first launch.
        with tempfile.NamedTemporaryFile(dir=secret.parent, delete=False) as f:
            f.write(secrets.token_bytes(32))
        try:
            os.link(f.name, secret)
        except FileExistsError:
            pass
        finally:
            os.unlink(f.name)
    app.secret_key = secret.read_bytes()
    app.teardown_appcontext(close)
    app.register_blueprint(api)
    with app.app_context():
        initialize()
        if app.config['DEMO']:
            seed()

    @app.before_request
    def protect():
        if request.endpoint == 'static':
            return
        if request.method not in ('GET','HEAD','OPTIONS'):
            if app.config['DEMO']:
                abort(403, 'The synthetic demo is read-only.')
            token = request.headers.get('X-CSRF-Token') or request.form.get('csrf') or ''
            if not session.get('csrf') or not hmac.compare_digest(token.encode(), session['csrf'].encode()):
                abort(403, 'Session token expired. Refresh the page.')
        if request.endpoint != 'login' and not (app.config['DEMO'] or session.get('admin')):
            if request.path.startswith('/api/'):
                abort(401, 'Please sign in.')
            return redirect('/login')

    @app.after_request
    def headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Permissions-Policy'] = "camera=()" if app.config['DEMO'] else "camera=(self)"
        response.headers['Content-Security-Policy'] = "default-src 'self'; object-src 'none'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:"
        return response

    @app.errorhandler(HTTPException)
    def error(err):
        return dict(error=err.description), err.code

    @app.context_processor
    def context():
        token = '' if app.config['DEMO'] else session.setdefault('csrf', secrets.token_urlsafe(32))
        return dict(csrf=token, demo=app.config['DEMO'])

    @app.route('/login',methods=['GET','POST'])
    def login():
        if app.config['DEMO']:
            return redirect('/')
        message = None
        if request.method == 'POST':
            row = db().execute("SELECT * FROM admins WHERE username=?", (request.form.get('username',''),)).fetchone()
            if row and check_password_hash(row['password_hash'],request.form.get('password','')):
                session.clear()
                session.update(admin=row['id'], username=row['username'])
                session.permanent = True
                return redirect('/')
            message = 'Username or password is incorrect.'
        return render_template('login.html', error=message), 401 if message else 200

    @app.post('/logout')
    def logout():
        session.clear()
        return redirect('/login')

    @app.get('/')
    def home():
        return render_template('index.html')

    @app.cli.command('create-admin')
    @click.option('--username',prompt=True)
    @click.password_option()
    def create_admin(username,password):
        if app.config['DEMO'] or not username.strip() or not valid_password(password):
            raise click.ClickException('Use local mode, a nonempty username and a password of 5 or more characters starting with a capital letter and including a symbol such as ! or @.')
        with write() as conn:
            if conn.execute('SELECT id FROM admins WHERE username=?',(username.strip(),)).fetchone():
                raise click.ClickException('Username already exists.')
            conn.execute('INSERT INTO admins(username,password_hash) VALUES(?,?)',(username.strip(),generate_password_hash(password)))
        click.echo('Administrator created.')

    return app


if __name__ == '__main__':
    create_app().run(host='127.0.0.1',port=5050)
""",

'config.py': """import os
from pathlib import Path
import unicodedata
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def valid_password(value):
    return isinstance(value, str) and len(value) >= 5 and value[0].isupper() and any(
        unicodedata.category(char)[0] in ('P', 'S') for char in value
    )


def settings():
    return dict(DATA_ROOT=ROOT, DEMO=os.getenv("FACETRACK_DEMO") == "1",
                THRESHOLD=float(os.getenv("FACETRACK_THRESHOLD", "55")),
                MAX_CONTENT_LENGTH=2 * 1024 * 1024, SESSION_COOKIE_HTTPONLY=True,
                SESSION_COOKIE_SAMESITE="Strict", PERMANENT_SESSION_LIFETIME=28800)
""",

'database.py': """import sqlite3
from contextlib import contextmanager
from flask import current_app, g

SCHEMA = \"\"\"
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
\"\"\"


ATTENDANCE_SCHEMA = \"\"\"CREATE TABLE IF NOT EXISTS attendance(
 id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students ON DELETE CASCADE,
 day TEXT NOT NULL, time TEXT NOT NULL, method TEXT NOT NULL CHECK(method IN ('Manual','Face scan')),
 class_id INTEGER NOT NULL DEFAULT 1 REFERENCES classes, arrival TEXT NOT NULL DEFAULT 'Unscheduled',
 UNIQUE(student_id,day,class_id))\"\"\"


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
""",

'models/__init__.py': """""",

'models/student.py': """import re
from datetime import date
from werkzeug.exceptions import BadRequest, NotFound
from database import db

FIELDS = ('name', 'roll', 'department', 'semester', 'email')
PROFILE_LIMITS = dict(program=100, section=50, academic_year=30, phone=32,
                      birth_date=10, address=500, guardian_name=100, guardian_phone=32)
PROFILE_COLUMNS = ', '.join(PROFILE_LIMITS)
SELECT = f\"\"\"SELECT s.*, {PROFILE_COLUMNS}, COALESCE((SELECT granted FROM consent WHERE student_id=s.id ORDER BY id DESC LIMIT 1),0) AS consent
            FROM students s LEFT JOIN student_profiles p ON p.student_id=s.id\"\"\"


def student(sid):
    row = db().execute(SELECT + " WHERE s.id=?", (sid,)).fetchone()
    if not row:
        raise NotFound("Student not found.")
    return dict(row)


def validate(body):
    values = []
    for field in FIELDS:
        value = body.get(field)
        if field == 'semester':
            if not str(value).isdigit() or len(str(value)) > 2 or not 1 <= int(value) <= 12:
                raise BadRequest("Semester must be between 1 and 12.")
            value = int(value)
        elif not isinstance(value, str) or not 1 <= len(value.strip()) <= (254 if field == 'email' else 100):
            raise BadRequest(f"Enter a valid {field}.")
        else:
            value = value.strip()
        values.append(value)
    if not re.fullmatch(r'[^\\s@]+@[^\\s@]+\\.[^\\s@]+', values[-1]):
        raise BadRequest("Enter a valid email address.")
    return values


def save_profile(sid, body):
    values = []
    for field, limit in PROFILE_LIMITS.items():
        value = body.get(field)
        if value is None or value == '':
            values.append(None)
            continue
        if not isinstance(value, str) or len(value.strip()) > limit:
            raise BadRequest(f"Check the {field.replace('_', ' ')} field.")
        value = value.strip()
        if field in ('phone', 'guardian_phone') and value:
            digits = re.sub(r'[^0-9]', '', value)
            if not re.fullmatch(r'[+0-9(). -]+', value) or not 7 <= len(digits) <= 15:
                raise BadRequest("Enter a phone number with 7 to 15 digits.")
        if field == 'birth_date' and value:
            try:
                birthday = date.fromisoformat(value)
                if birthday > date.today() or birthday.isoformat() != value:
                    raise ValueError
            except ValueError:
                raise BadRequest("Enter a valid birth date on or before today.")
        values.append(value or None)
    placeholders = ', '.join('?' for _ in values)
    updates = ', '.join(f'{key}=excluded.{key}' for key in PROFILE_LIMITS)
    db().execute(f"INSERT INTO student_profiles(student_id,{PROFILE_COLUMNS}) VALUES(?,{placeholders}) "
                 f"ON CONFLICT(student_id) DO UPDATE SET {updates}", [sid, *values])
""",

'requirements.txt': """Flask>=3.1,<4
opencv-contrib-python>=4.10,<5
numpy>=1.26,<3
pandas>=2.2,<4
openpyxl>=3.1,<4
python-dotenv>=1,<2
waitress>=3,<4
Pillow>=10,<13
""",

'routes/__init__.py': """""",

'routes/api.py': """from datetime import date, datetime
from io import BytesIO
import sqlite3

import pandas as pd
from flask import Blueprint, request, send_file, session
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.exceptions import BadRequest, Forbidden, NotFound

from database import db, write
from models.student import SELECT, student, validate, save_profile, PROFILE_LIMITS
from services.attendance import history, record, stats, clock_time, missing_checkins
from config import valid_password
from services.detection import face_crop
from services.recognition import match
from services.training import add_sample, erase, train, folder, model_path

api = Blueprint('api', __name__, url_prefix='/api')


def body():
    data = request.get_json()
    if not isinstance(data, dict):
        raise BadRequest('Send a JSON object.')
    return data


def consent(sid, value):
    if type(value) is not bool:
        raise BadRequest("Consent must be true or false.")
    db().execute("INSERT INTO consent(student_id,granted,changed) VALUES(?,?,?)",
                 (sid, value, datetime.now().isoformat(timespec='seconds')))


@api.post('/account/password')
def change_password():
    data = body()
    current = data.get('current')
    new = data.get('new')
    if not isinstance(current, str) or not current:
        raise BadRequest('Enter your current password.')
    if not valid_password(new):
        raise BadRequest('Use at least 5 characters starting with a capital letter and including a symbol such as ! or @.')
    if new != data.get('confirmation'):
        raise BadRequest('The new passwords do not match.')
    if current == new:
        raise BadRequest('Choose a password different from the current one.')
    with write() as conn:
        row = conn.execute('SELECT password_hash FROM admins WHERE id=?', (session['admin'],)).fetchone()
        if not row or not check_password_hash(row['password_hash'], current):
            raise Forbidden('Current password is incorrect.')
        conn.execute('UPDATE admins SET password_hash=? WHERE id=?',
                     (generate_password_hash(new), session['admin']))
    session.clear()
    return '', 204


@api.get('/students')
def students():
    rows = [dict(row) for row in db().execute(SELECT + ' ORDER BY s.name')]
    days = {r[0] for r in db().execute('SELECT DISTINCT day FROM attendance')} | {date.today().isoformat()}
    totals = dict(db().execute('SELECT student_id,count(DISTINCT day) FROM attendance GROUP BY student_id'))
    for row in rows:
        row['rate'] = round(100 * totals.get(row['id'], 0) / max(1,sum(d >= row['joined'] for d in days)), 1)
        row['samples'] = len(list((folder('dataset') / str(row['id'])).glob('*.png')))
    return rows


@api.post('/students')
def create_student():
    data = body()
    with write():
        sid = insert_student(data)
    return student(sid), 201


def insert_student(data):
    sid = db().execute('INSERT INTO students(name,roll,department,semester,email,joined) VALUES(?,?,?,?,?,?)',
                       (*validate(data), date.today().isoformat())).lastrowid
    save_profile(sid, data)
    consent(sid, data.get('consent', False))
    return sid


@api.post('/students/import')
def import_students():
    from services.roster_import import read_roster
    entries = read_roster(request.files.get('file'))
    with write():
        for row, data in entries:
            try:
                insert_student(data)
            except sqlite3.IntegrityError:
                raise BadRequest(f'Row {row}: duplicate roll number. No students imported.')
            except BadRequest as error:
                raise BadRequest(f'Row {row}: {error.description} No students imported.')
    return dict(imported=len(entries)), 201


@api.post('/classes')
def create_class():
    data = body()
    name = data.get('name')
    if not isinstance(name,str) or not 1 <= len(name.strip()) <= 100:
        raise BadRequest('Enter a class name of 1 to 100 characters.')
    start = clock_time(data.get('start_time'))
    with write() as conn:
        try:
            cid = conn.execute('INSERT INTO classes(name,start_time) VALUES(?,?)',(name.strip(),start)).lastrowid
        except sqlite3.IntegrityError:
            raise BadRequest('A class with that name already exists.')
    return dict(id=cid, name=name.strip(), start_time=start), 201


@api.patch('/students/<int:sid>')
def update_student(sid):
    data = body()
    with write() as conn:
        old = student(sid)
        conn.execute('UPDATE students SET name=?,roll=?,department=?,semester=?,email=? WHERE id=?',
                     (*validate(old | data),sid))
        if PROFILE_LIMITS.keys() & data.keys():
            save_profile(sid, old | data)
        if 'consent' in data:
            if type(data['consent']) is not bool:
                raise BadRequest("Consent must be true or false.")
            if old['consent'] != data['consent']:
                consent(sid, data['consent'])
                if not data['consent']:
                    erase(sid)
    return student(sid)


@api.delete('/students/<int:sid>')
def delete_student(sid):
    with write() as conn:
        row = student(sid)
        if row['consent']:
            erase(sid)
        conn.execute('DELETE FROM students WHERE id=?', (sid,))
    return '', 204


@api.post('/students/<int:sid>/samples')
def sample(sid):
    with write():
        if not student(sid)['consent']:
            raise Forbidden('Facial enrollment requires explicit consent.')
        return dict(samples=add_sample(sid, face_crop(request.get_data()))), 201


@api.get('/model/status')
def model_status():
    return dict(ready=model_path().is_file())


@api.post('/model/train')
def training():
    with write():
        return train()


@api.post('/recognize')
def recognize():
    face = face_crop(request.get_data())
    with write():
        s = match(face)
        if s is None:
            return dict(matched=False)
        added, arrival = record(s['id'], date.today().isoformat(), 'Face scan', request.args.get('class_id',1))
        return dict(matched=True, name=s['name'], roll=s['roll'], recorded=added, arrival=arrival)


@api.get('/attendance/missing')
def missing():
    return missing_checkins(request.args.get('date', date.today().isoformat()))


@api.get('/attendance')
def attendance():
    return history(request.args)


@api.post('/attendance')
def manual():
    data = body()
    if type(data.get('student_id')) is not int:
        raise BadRequest("Select a student.")
    with write():
        added, arrival = record(data['student_id'], data.get('date',date.today().isoformat()), 'Manual',
                                data.get('class_id',1), data.get('time'))
    return dict(recorded=added, arrival=arrival), 201 if added else 200


@api.delete('/attendance/<int:aid>')
def correct(aid):
    with write() as conn:
        if not conn.execute('DELETE FROM attendance WHERE id=?', (aid,)).rowcount:
            raise NotFound("Attendance record not found.")
    return '', 204


@api.get('/dashboard')
def dashboard():
    return stats()


@api.get('/reports/<fmt>')
def download(fmt):
    if fmt not in ('csv','xlsx'):
        raise BadRequest("Choose csv or xlsx.")
    fields = ['name','roll','department','semester','day','time','method','class_name','arrival']
    frame = pd.DataFrame(history(request.args), columns=fields)
    # Neutralize spreadsheet formulas in user-controlled text.
    for col in ['name','roll','department','class_name']:
        frame[col] = frame[col].map(lambda v: "'" + v if v.lstrip().startswith(('=', '+', '-', '@')) or v.startswith(('\\r','\\n','\\t')) else v)
    out = BytesIO()
    if fmt == 'csv':
        out.write(frame.to_csv(index=False).encode('utf-8-sig'))
    else:
        frame.to_excel(out, index=False, engine='openpyxl')
    out.seek(0)
    return send_file(out, as_attachment=True, download_name='attendance.'+fmt)


@api.app_errorhandler(sqlite3.IntegrityError)
def integrity(_err):
    return dict(error='This record conflicts with existing data. Check the roll number.'), 409
""",

'services/__init__.py': """""",

'services/attendance.py': """import re
from datetime import date, datetime, timedelta
from werkzeug.exceptions import BadRequest
from database import db
from models.student import student


def checked_day(raw):
    try:
        day = date.fromisoformat(raw)
        if day > date.today() or day.isoformat() != raw:
            raise ValueError
    except (TypeError, ValueError):
        raise BadRequest("Choose today or an earlier date in YYYY-MM-DD format.")
    return day.isoformat()


def clock_time(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', value):
        raise BadRequest('Enter a time in HH:MM format.')
    return value


def record(sid, day, method, class_id=1, arrival_time=None):
    s = student(sid)
    day = checked_day(day)
    if day < s['joined']:
        raise BadRequest("This date is before registration.")
    if not isinstance(class_id,(int,str)) or isinstance(class_id,bool) or not str(class_id).isdigit():
        raise BadRequest('Select a class.')
    course = db().execute('SELECT start_time FROM classes WHERE id=?',(class_id,)).fetchone()
    if course is None:
        raise BadRequest('Class does not exist.')
    stamp = clock_time(arrival_time) + ':00' if arrival_time else datetime.now().strftime('%H:%M:%S')
    if course['start_time'] and day != date.today().isoformat() and not arrival_time:
        raise BadRequest('Enter the actual arrival time for a past class.')
    status = 'Unscheduled'
    if course['start_time']:
        status = 'Late' if stamp[:5] > course['start_time'] else 'On time'
    result = db().execute(\"\"\"INSERT INTO attendance(student_id,day,time,method,class_id,arrival) VALUES(?,?,?,?,?,?)
                             ON CONFLICT(student_id,day,class_id) DO NOTHING\"\"\",
                          (sid, day, stamp, method, class_id, status))
    if not result.rowcount:
        status = db().execute('SELECT arrival FROM attendance WHERE student_id=? AND day=? AND class_id=?',
                              (sid, day, class_id)).fetchone()[0]
    return bool(result.rowcount), status


def history(args):
    where, params = [], []
    for key, column in [('student_id','a.student_id'), ('date','a.day'), ('class_id','a.class_id'), ('arrival','a.arrival'), ('department','s.department'), ('semester','s.semester')]:
        if args.get(key):
            where.append(column + '=?')
            params.append(args[key])
    if args.get('q'):
        where.append('(instr(lower(s.name),lower(?)) OR instr(lower(s.roll),lower(?)))')
        params.extend([args['q']] * 2)
    sql = \"\"\"SELECT a.id,s.id student_id,s.name,s.roll,s.department,s.semester,a.day,a.time,a.method,a.class_id,c.name class_name,a.arrival
             FROM attendance a JOIN classes c ON c.id=a.class_id JOIN students s ON s.id=a.student_id\"\"\"
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    return [dict(r) for r in db().execute(sql + ' ORDER BY a.day DESC,a.time DESC,a.id DESC', params)]


def stats():
    today = date.today()
    roster = [r[0] for r in db().execute("SELECT joined FROM students")]
    counts = dict(db().execute("SELECT day,count(DISTINCT student_id) FROM attendance GROUP BY day"))
    total, present = len(roster), counts.get(today.isoformat(), 0)
    def bucket(first, last):
        days = [d for d in counts.keys() | {today.isoformat()} if first.isoformat() <= d <= last.isoformat()]
        possible = sum(sum(joined <= d for joined in roster) for d in days)
        actual = sum(counts.get(d, 0) for d in days)
        return round(100 * actual / possible, 1) if possible else 0
    series = {}
    for mode, length in [('Daily',7), ('Weekly',6), ('Monthly',6)]:
        points = []
        end = today
        for _ in range(length):
            first = end if mode == 'Daily' else end - timedelta(days=end.weekday()) if mode == 'Weekly' else end.replace(day=1)
            points.append(dict(label=first.strftime('%b' if mode == 'Monthly' else '%d %b'), rate=bucket(first,end)))
            end = first - timedelta(days=1)
        series[mode] = points[::-1]
    return dict(classes=[dict(r) for r in db().execute("SELECT * FROM classes ORDER BY id")], total=total, present=present, absent=total-present, rate=round(100*present/total,1) if total else 0,
                series=series, date=today.isoformat())


def missing_checkins(day):
    day = checked_day(day)
    rows = db().execute(\"\"\"SELECT s.name,s.roll,s.department,s.semester FROM students s
                           WHERE s.joined <= ? AND NOT EXISTS (
                               SELECT 1 FROM attendance a WHERE a.student_id=s.id AND a.day=?)
                           ORDER BY s.name COLLATE NOCASE,s.roll\"\"\", (day, day))
    return [dict(row) for row in rows]
""",

'services/demo.py': """from datetime import date, timedelta
from database import write


def seed():
    names = ['Aanya Mehta','Dev Kapoor','Ira Shah','Kabir Roy','Maya Rao','Neel Joshi','Riya Das','Vihaan Sen',
             'Ada Grey','Ben Stone','Cara Reed','Drew West','Eli Park','Faye Hall','Gus Ford','Hope Dale',
             'Ian Lake','June Bell','Kai Lane','Lia Moon','Max Cole','Nia Page','Omar Vale','Pia Bloom']
    today = date.today()
    with write() as conn:
        conn.execute("INSERT INTO classes(id,name,start_time) VALUES(2,'Data Structures','09:15')")
        for i,name in enumerate(names, start=1):
            conn.execute('INSERT INTO students VALUES(?,?,?,?,?,?,?)',
                         (i,name,f'FT-{1000+i}', ['Computer Science','Design','Electronics'][i%3],
                          1+i%6,f'demo{i}@example.invalid',(today-timedelta(days=170)).isoformat()))
            conn.execute('INSERT INTO consent(student_id,granted,changed) VALUES(?,0,?)',(i,today.isoformat()))
            for offset in range(165):
                d = today-timedelta(days=offset)
                if (offset and d.weekday() >= 5) or (i+offset*7)%24 < 3+offset%5:
                    continue
                conn.execute('INSERT INTO attendance(student_id,day,time,method,class_id,arrival) VALUES(?,?,?,?,?,?)',
                             (i,d.isoformat(),f'09:{i:02}:00','Manual' if i%5==0 else 'Face scan',2,'Late' if i>15 else 'On time'))
""",

'services/detection.py': """import struct
import cv2
import numpy as np
from werkzeug.exceptions import BadRequest

def face_crop(data):
    # Check JPEG dimensions before allocating a decompressed image.
    from PIL import Image
    from io import BytesIO
    try:
        with Image.open(BytesIO(data)) as img:
            if img.format != 'JPEG' or max(img.size) > 1600:
                raise ValueError
    except (OSError, ValueError, Image.DecompressionBombError, struct.error):
        raise BadRequest("Send a JPEG frame up to 1600 pixels wide and tall.")
    try:
        gray = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    except cv2.error:
        gray = None
    if gray is None:
        raise BadRequest("Unreadable frame.")
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
    faces = detector.detectMultiScale(gray, 1.15, 5, minSize=(60, 60))
    if len(faces) != 1:
        raise BadRequest("Position exactly one face in the frame.")
    x, y, w, h = faces[0]
    return cv2.equalizeHist(cv2.resize(gray[y:y+h, x:x+w], (128, 128)))
""",

'services/recognition.py': """import cv2
from flask import current_app
from werkzeug.exceptions import Conflict
from models.student import student
from services.training import model_path


def match(face):
    if not model_path().exists():
        raise Conflict("Train the face model before starting a scan.")
    model = cv2.face.LBPHFaceRecognizer_create()
    model.read(str(model_path()))
    sid, distance = model.predict(face)
    if sid < 0 or distance > current_app.config['THRESHOLD']:
        return None
    record = student(sid)
    return record if record['consent'] else None
""",

'services/training.py': """import shutil
from pathlib import Path
import cv2
import numpy as np
from flask import current_app
from werkzeug.exceptions import Conflict
from database import db
from models.student import SELECT


def folder(name):
    return Path(current_app.config['DATA_ROOT']) / name


def model_path():
    return folder('trained_models') / 'faces.yml'


def erase(sid):
    # Invalidate first so even an interrupted removal cannot use an old model.
    model_path().unlink(missing_ok=True)
    path = folder('dataset') / str(sid)
    if path.exists():
        shutil.rmtree(path)


def add_sample(sid, face):
    path = folder('dataset') / str(sid)
    path.mkdir(mode=0o700, exist_ok=True)
    count = len(list(path.glob('*.png')))
    if count >= 30:
        raise Conflict("Sample limit reached. Train the model.")
    if not cv2.imwrite(str(path / f'{count:02}.png'), face):
        raise IOError("Could not save the sample.")
    return count + 1


def train():
    images, labels = [], []
    for s in db().execute(SELECT):
        files = sorted((folder('dataset') / str(s['id'])).glob('*.png'))
        if s['consent'] and len(files) >= 5:
            for path in files:
                images.append(cv2.imread(str(path), cv2.IMREAD_GRAYSCALE))
                labels.append(s['id'])
    if not labels:
        raise Conflict("Capture at least five samples for one consenting student.")
    model = cv2.face.LBPHFaceRecognizer_create()
    model.train(images, np.array(labels, dtype=np.int32))
    temp = model_path().with_suffix('.tmp.yml')
    try:
        model.write(str(temp))
        temp.replace(model_path())
    finally:
        temp.unlink(missing_ok=True)
    return dict(students=len(set(labels)), samples=len(images))
""",

'static/css/app.css': """:root{--bg:#f5f6f3;--panel:#fff;--ink:#172e29;--muted:#65766e;--line:#dce2dc;--soft:#eef4ef;--accent:#17775e;--side:#112f2a;--mint:#a9efd9}
body.dark{--bg:#122621;--panel:#1b332d;--ink:#eef7ef;--muted:#acc0b6;--line:#385047;--soft:#284238;--accent:#85debc}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif}h1,h2,h3,p{margin:0}h1{font-size:clamp(30px,3vw,45px);letter-spacing:-.055em;font-weight:650}h2{font-size:19px;font-weight:650;letter-spacing:-.035em}button,a.btnx{font:inherit;border:1px solid var(--line);border-radius:8px;background:var(--panel);color:var(--ink);padding:9px 14px;text-decoration:none;cursor:pointer;font-weight:550}button:hover,a.btnx:hover{filter:brightness(.94)}button:disabled{opacity:.55;cursor:wait}.primary{background:#176e56;color:white;border-color:transparent}.shell{display:grid;grid-template-columns:220px minmax(0,1fr);min-height:100vh}aside{padding:29px 16px 16px;background:var(--side);color:#e2f2e9;display:flex;flex-direction:column;position:sticky;top:0;height:100vh}.brand{font-weight:650;letter-spacing:-1px;font-size:25px;display:flex;align-items:center;gap:8px}.brand small{border:1px solid #719488;color:#b7d8c8;border-radius:5px;font:11px monospace;padding:3px}.brand-icon{border-radius:10px;background:#a6eaca;color:#143e31;padding:1px 8px;font-size:27px}.nav-label,.overline{font:600 10px/1.5 ui-monospace,monospace;letter-spacing:.14em}.nav-label{color:#90b1a3;margin:52px 12px 12px}nav,.side-foot{display:grid;gap:5px}aside button{display:flex;align-items:center;gap:12px;width:100%;text-align:left;background:none;border:0;color:#bed3c8;padding:12px}nav button.active{background:#285044;color:#c3f7d9}.ico{width:19px;height:19px;stroke:currentColor;stroke-width:1.65;fill:none;vertical-align:middle;stroke-linecap:round;stroke-linejoin:round}.side-foot{margin-top:auto}.account{border-top:1px solid #3c574c;padding:18px 3px 0;display:flex;align-items:center;gap:10px}.account small,td small{display:block;color:var(--muted)}.account small{color:#a6c0b1}.avatar{background:#d5e8df;color:#285d4e;border-radius:50%;width:34px;height:34px;display:inline-grid;place-items:center;font-weight:650;font-size:12px;flex-shrink:0}header{height:64px;padding:0 4%;border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;font-size:13px;color:var(--muted)}header b{margin:0 10px;color:#9ca99e}.live,.pill{display:inline-flex;align-items:center;gap:7px;background:var(--soft);color:var(--accent);padding:4px 9px;border-radius:20px;font-size:12px}.live em{width:7px;height:7px;border-radius:50%;background:#459e78}#content{max-width:1580px;margin:auto;padding:30px 4% 50px}.heading,.panel-head,.dialog-head{display:flex;justify-content:space-between;align-items:center;gap:15px}.heading{margin-bottom:25px}.heading p,.sub{margin-top:5px;color:var(--muted)}.overline{color:var(--accent);margin-bottom:7px}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:18px}.cardx,.metric{background:var(--panel);border:1px solid var(--line);border-radius:13px}.metric{padding:17px 19px}.metric label{display:flex;align-items:center;gap:9px;color:var(--muted);font-size:13px}.metric label .ico{box-sizing:content-box;background:var(--soft);padding:6px;border-radius:8px;color:var(--accent)}.metric strong{display:block;margin-top:10px;font-size:35px;letter-spacing:-.055em;line-height:1.1}.two{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(230px,1fr);gap:18px;margin-bottom:18px}.cardx{padding:21px;min-width:0}.chart-wrap{height:210px;margin-top:20px}.seg{display:flex;gap:2px;flex-wrap:wrap;background:var(--bg);padding:3px;border-radius:7px}.seg button{border:0;padding:5px 8px;font-size:11px;background:transparent;color:var(--muted)}.seg button.on{background:var(--panel);color:var(--ink);box-shadow:0 1px 4px #16322622}.station,.login-art{background-color:#102f2b;background-image:linear-gradient(#74b79610 1px,transparent 1px),linear-gradient(90deg,#74b79610 1px,transparent 1px);background-size:22px 22px;color:#e4f8ee;position:relative;overflow:hidden}.station{padding:18px 21px;display:flex;flex-direction:column;align-items:flex-start}.station .overline,.login-art .overline{color:#a6dac7}.face-art{width:100%;height:155px;object-fit:contain}.station button{background:#b9f0d7;color:#163f31;border:0;margin-top:11px}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;margin-top:14px}th,td{padding:11px 10px;border-bottom:1px solid var(--line);text-align:left}th{color:var(--muted);font-size:11px;font-weight:650;background:var(--soft)}td{font-size:13px}td:first-child{padding-left:8px}.person{display:flex;align-items:center;gap:9px}.empty{padding:35px 10px;text-align:center;color:var(--muted)}.tools{display:flex;gap:8px;flex-wrap:wrap;align-items:flex-end;margin:12px 0}.tools label{min-width:90px}.tools button,td button{padding:6px 9px;font-size:12px}label{display:block;color:var(--muted);font-size:13px}input,select{display:block;width:100%;border:1px solid var(--line);background:var(--panel);color:var(--ink);border-radius:7px;padding:9px 10px;font:inherit}.tools input,.tools select{max-width:185px}.gridform{display:grid;grid-template-columns:1fr 1fr;gap:12px}.wide{grid-column:1/-1}input[type=checkbox]{display:inline;width:auto}.dialog-head{margin-bottom:18px}dialog{background:var(--panel);color:var(--ink);border:1px solid var(--line);padding:22px;border-radius:15px;width:min(470px,94vw);box-shadow:0 16px 90px #10251f33}dialog::backdrop{background:#10251f88}#dismiss{border:0;font-size:22px;padding:0 7px}#notice{position:fixed;bottom:20px;right:20px;background:#163d32;color:white;padding:12px 18px;border-radius:10px;z-index:10;max-width:90vw}#notice:empty{display:none}.camera{aspect-ratio:4/3;background:#0c211f;border-radius:10px;display:grid;place-items:center;overflow:hidden}.camera>*{grid-area:1/1}.camera .face-art{height:80%}video{width:100%;transform:scaleX(-1)}video:not([src]){min-height:0}.scan-layout{display:grid;grid-template-columns:2fr 1fr;gap:18px}.login{min-height:100vh;display:grid;grid-template-columns:1fr 1fr;align-items:center}.login-art{height:100%;display:flex;flex-direction:column;justify-content:space-between;padding:8%}.login-art .face-art{height:45vh}.login-art h2{font-size:32px}.login-box{width:min(80%,370px);margin:auto}.login-box p:not(.overline){color:var(--muted);margin:14px 0}.login-box label{margin:16px 0}.login-box button{width:100%}.loading{padding:30px;color:var(--muted)}.loading:before{content:'';display:inline-block;width:14px;height:14px;border:2px solid var(--line);border-top-color:var(--accent);border-radius:50%;margin-right:8px;animation:spin .7s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}:focus-visible{outline:3px solid #41ac87;outline-offset:2px}
@media(max-width:1050px){.shell{grid-template-columns:180px minmax(0,1fr)}.two{grid-template-columns:minmax(0,1.4fr) minmax(200px,1fr)}.panel-head{flex-wrap:wrap}.metric{padding:12px}.metric label{gap:5px}}
@media(max-width:760px){.shell,.login{display:block}aside{height:auto;position:static;padding:12px}.brand{font-size:21px}.nav-label,.account{display:none}nav{display:flex;overflow:auto;margin-top:10px}aside button{font-size:12px;padding:8px;gap:5px;white-space:nowrap}aside .side-foot{position:absolute;top:12px;right:12px;display:flex}.side-foot .ico{display:none}header{height:45px}.metrics{grid-template-columns:1fr 1fr}.two,.scan-layout{grid-template-columns:1fr}.station .face-art{height:145px}.heading{align-items:flex-start;flex-wrap:wrap}#content{padding:21px 4%}.login-art{height:190px;padding:20px}.login-art .face-art{position:absolute;height:170px;width:200px;right:0;top:0}.login-art h2{font-size:22px}.login-box{padding:40px 0}.cardx{padding:16px}}
""",

'static/js/app.js': """'use strict';
const $ = s => document.querySelector(s);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const demo = document.body.dataset.demo === 'yes';
const iconPaths = {
 grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
 users:'M16 21v-2a5 5 0 00-5-5H8a5 5 0 00-5 5v2 M13 7a4 4 0 11-8 0 4 4 0 018 0 M17 4a4 4 0 010 7 M21 21v-2a5 5 0 00-4-5',
 calendar:'M3 6h18v15H3z M7 3v6 M17 3v6 M3 11h18',
 scan:'M3 9V3h6 M15 3h6v6 M21 15v6h-6 M9 21H3v-6 M6 12h12',
 moon:'M20 15a9 9 0 01-11-12 9 9 0 1011 12z',
 exit:'M9 3H3v18h6 M9 12h12 M16 7l5 5-5 5',
 check:'M3 12l6 6L21 6', absent:'M4 12h16', rate:'M4 18l6-7 4 3 6-10'};
const icon = k => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="${iconPaths[k]}"/></svg>`;
document.querySelectorAll('[data-icon]').forEach(n => n.outerHTML = icon(n.dataset.icon));
let roster=[], rows=[], summary, view='', chart, stream, cameraRun=0, pageRun=0, noteTimer;
let enrollmentStudent = '';
const pages=['Overview','Students','Attendance','Face scanner','Database'];
const notice = msg => {$('#notice').textContent=msg; clearTimeout(noteTimer);noteTimer=setTimeout(()=>$('#notice').textContent='',4500);};
async function api(path,method='GET',data) {
  const headers={'X-CSRF-Token':$('meta[name=csrf]').content};
  if(data !== undefined && !(data instanceof FormData)) headers['Content-Type']=data instanceof Blob?'image/jpeg':'application/json';
  const res=await fetch('/api/'+path,{method,headers,body:data instanceof Blob || data instanceof FormData?data:JSON.stringify(data)});
  if(res.status===401){location.assign('/login');throw Error('Sign in again.');}
  if(!res.ok){const err=await res.json().catch(()=>({}));throw Object.assign(new Error(err.error||'Request failed. Try again.'),{status:res.status});}
  return res.status===204?null:res.json();
}
const action=(name,label,cls='')=>`<button class="${cls}" data-action="${name}">${label}</button>`;
const heading=(title,sub,buttons='')=>`<div class="heading"><div><h1>${title}</h1><p>${sub}</p></div><div>${buttons}</div></div>`;
const person=s=>`<div class="person"><span class="avatar">${esc(s.name.split(/\\s+/).slice(0,2).map(w=>w[0]).join(''))}</span><div><strong>${esc(s.name)}</strong><small>${esc(s.roll)}</small></div></div>`;
function table(head,body,empty){return `<div class="scroll"><table><thead><tr>${head.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${body.join('')}</tbody></table></div>${body.length?'':'<p class="empty">'+empty+'</p>'}`;}
function attendanceTable(records,editable=false){
 const heads=['Student','Department','Class','Date','Check-in','Arrival','Method'];
 if(editable&&!demo) heads.push('Correction');
 return table(heads,records.map(r=>`<tr><td>${person(r)}</td><td>${esc(r.department)}</td><td>${esc(r.class_name)}</td><td>${esc(r.day)}</td><td>${esc(r.time)}</td><td>${esc(r.arrival)}</td><td><span class="pill">${esc(r.method)}</span></td>${editable&&!demo?'<td>'+action('correct:'+r.id,'Remove')+'</td>':''}</tr>`),'No attendance records for this selection.');
}
function overview(){
 const date=new Date(summary.date+'T12:00:00').toLocaleDateString('en-US',{weekday:'long',month:'long',day:'numeric',year:'numeric'});
 const cards=[['Registered students',summary.total,'users'],['Present today',summary.present,'check'],['Absent today',summary.absent,'absent'],['Attendance rate',summary.rate+'%','rate']];
 $('#content').innerHTML=heading('Attendance overview',date,action('missing','Missing check-ins')+' '+(demo?'':action('manual','＋ Manual check-in','primary')))+
 `<div class="metrics">${cards.map(([k,v,i])=>`<div class="metric"><label>${icon(i)} ${k}</label><strong>${v}</strong></div>`).join('')}</div>
 <div class="two"><section class="cardx"><div class="panel-head"><div><p class="overline">ANALYTICS</p><h2>Attendance trend</h2></div><div class="seg">${['Daily','Weekly','Monthly'].map(k=>action('chart:'+k,k)).join('')}</div></div><div class="chart-wrap"><canvas id="chart" aria-label="Attendance rate over time" role="img"></canvas></div></section>
 <section class="station cardx"><p class="overline">RECOGNITION STATION</p><canvas class="face-art" aria-hidden="true"></canvas><h2>Face scanner</h2>${action('scanner',demo?'Preview scanner →':'Open scanner →')}</section></div>
 <section class="cardx"><div class="panel-head"><div><p class="overline">ATTENDANCE LOG</p><h2>Recent check-ins</h2></div>${action('history','View all →')}</div>${attendanceTable(rows.slice(0,5))}</section>`;
 drawFace($('.face-art'));plot('Daily');
}
function plot(mode){
 chart?.destroy();
 document.querySelectorAll('.seg button').forEach(b=>b.classList.toggle('on',b.textContent===mode));
 const pts=summary.series[mode],ctx=$('#chart').getContext('2d'),gradient=ctx.createLinearGradient(0,0,0,210);
 gradient.addColorStop(0,'rgba(62,163,125,.32)');gradient.addColorStop(1,'rgba(62,163,125,.015)');
 const muted=getComputedStyle(document.body).getPropertyValue('--muted');
 chart=new Chart(ctx,{type:'line',data:{labels:pts.map(p=>p.label),datasets:[{label:'Attendance (%)',data:pts.map(p=>p.rate),fill:true,backgroundColor:gradient,borderColor:'#369974',borderWidth:2.5,tension:.25,pointRadius:3}]},options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{y:{min:0,max:100,ticks:{color:muted,stepSize:25,callback:v=>v+'%'},grid:{color:'#879c8c30'}},x:{ticks:{color:muted},grid:{display:false}}}}});
}
function databasePage(){
 const recentStudents=[...roster].sort((a,b)=>b.id-a.id).slice(0,5);
 const studentRows=recentStudents.map(s=>`<tr><td>${person(s)}</td><td>${esc(s.department)}</td><td>${esc(s.joined)}</td></tr>`);
 const classRows=summary.classes.map(c=>`<tr><td>${esc(c.name)}</td><td>${esc(c.start_time || 'Unscheduled')}</td></tr>`);
 const studentActions=demo?'':action('add','Add student','primary')+' '+action('import','Import CSV / Excel');
 const classAction=demo?'':action('newclass','Add class');
 const attendanceAction=demo?'':action('manual','Add check-in');
 $('#content').innerHTML=heading('Database',demo?'Synthetic records · read-only':'Records are saved in SQLite on this Mac.')+
   `<section class="cardx mb-3"><div class="panel-head"><h2>Students (${roster.length})</h2><div>${studentActions}</div></div>
   <p class="sub">Latest registrations</p>${table(['Student','Department','Registered on'],studentRows,'No students registered yet.')}</section>
   <section class="cardx mb-3"><div class="panel-head"><h2>Classes (${classRows.length})</h2>${classAction}</div>
   ${table(['Class','Start time'],classRows,'No classes saved.')}</section>
   <section class="cardx"><div class="panel-head"><h2>Attendance (${rows.length})</h2>${attendanceAction}</div>
   <p class="sub">Latest check-ins</p>${attendanceTable(rows.slice(0,5))}</section>`;
}
function directory(){
 $('#content').innerHTML=heading('Students','Manage registration, consent and enrollment.',demo?'':action('import','Import students')+' '+action('add','＋ Register student','primary'))+'<section class="cardx"><label>Find a student<input id="search" placeholder="Name or roll number"></label><div id="results"></div></section>';
 const show=()=>{const q=$('#search').value.toLowerCase();$('#results').innerHTML=table(['Student','Department','Semester','Attendance','Face consent','Manage'],roster.filter(s=>(s.name+' '+s.roll).toLowerCase().includes(q)).map(s=>`<tr><td>${person(s)}</td><td>${esc(s.department)}</td><td>${s.semester}</td><td>${s.rate}%</td><td>${s.consent?'Granted':'None'}</td>${demo?'<td>'+action('profile:'+s.id,'View profile')+'</td>':'<td>'+action('profile:'+s.id,'View profile')+' '+(s.consent ? action('enroll:'+s.id,'Add face')+' ' : '')+action('edit:'+s.id,'Edit')+' '+action('delete:'+s.id,'Delete')+'</td>'}</tr>`),'No matching students.');};
 $('#search').oninput=show;show();
}
function historyPage(){
 const opts=arr=>[...new Set(arr)].sort().map(v=>`<option>${esc(v)}</option>`).join('');
 $('#content').innerHTML=heading('Attendance','Review check-ins and download filtered reports.',demo?'':action('newclass','Add class')+' '+action('manual','＋ Manual check-in','primary'))+
 `<section class="cardx"><div class="tools"><label>Search<input id="query" placeholder="Name or roll number"></label><label>Date<input type="date" id="day"></label><label>Class<select id="filter-class"><option value="">All classes</option>${classOptions()}</select></label><label>Arrival<select id="arrival"><option value="">All arrivals</option><option>On time</option><option>Late</option><option>Unscheduled</option></select></label><label>Department<select id="dept"><option value="">All departments</option>${opts(roster.map(s=>s.department))}</select></label><label>Semester<select id="sem"><option value="">All semesters</option>${opts(roster.map(s=>s.semester))}</select></label></div><div class="tools"><a class="btnx" id="csv">Download CSV</a><a class="btnx" id="xlsx">Download Excel</a></div><div id="results"></div><div id="paging" class="tools"></div></section>`;
 let page=0;
 function show(){
 const q=$('#query').value.toLowerCase(),date=$('#day').value,dept=$('#dept').value,sem=$('#sem').value;
 const classId=$('#filter-class').value, arrival=$('#arrival').value;
 const filtered=rows.filter(r=>(r.name+' '+r.roll).toLowerCase().includes(q)&&(!classId||String(r.class_id)===classId)&&(!arrival||r.arrival===arrival)&&(!date||r.day===date)&&(!dept||r.department===dept)&&(!sem||String(r.semester)===sem));
 const params=new URLSearchParams({q,date,department:dept,semester:sem,class_id:classId,arrival});
 for(const fmt of ['csv','xlsx']) $('#'+fmt).href='/api/reports/'+fmt+'?'+params;
 $('#results').innerHTML=attendanceTable(filtered.slice(page*25,page*25+25),true);
 $('#paging').innerHTML=`<button id="prev" ${page===0?'disabled':''}>Previous</button><span>${page+1} / ${Math.max(1,Math.ceil(filtered.length/25))}</span><button id="next" ${(page+1)*25>=filtered.length?'disabled':''}>Next</button>`;
 $('#prev').onclick=()=>{page--;show();};$('#next').onclick=()=>{page++;show();};
 }
 document.querySelector('.tools').oninput=()=>{page=0;show();};show();
}
function modal(title,html){$('#modal-title').textContent=title;$('#modal-body').innerHTML=html;$('#dialog').showModal();}
function form(title,fields,save){
 modal(title,`<form id="entry" class="gridform">${fields}<p id="form-error" class="wide text-danger" role="alert"></p><button class="primary wide">Save</button></form>`);
 $('#entry').onsubmit=async e=>{e.preventDefault();const btn=e.submitter;btn.disabled=true;
 try{
   const next = await save(new FormData(e.target));
   if (next && e.target.isConnected && $('#dialog').open) { await next(); return; }
   if (e.target.isConnected) $('#dialog').close();
   await render();notice('Changes saved.');
 }
 catch(err){$('#form-error').textContent=err.message;}finally{btn.disabled=false;}};
}
const profileFields = [
 ['program','Program / course','text',100], ['section','Class / section','text',50],
 ['academic_year','Academic year','text',30], ['phone','Student phone','tel',32],
 ['birth_date','Date of birth','date',10], ['address','Address','text',500],
 ['guardian_name','Parent / guardian name','text',100], ['guardian_phone','Parent / guardian phone','tel',32]
];
function showProfile(s) {
 const fields = [['roll','Roll number'],['department','Department'],['semester','Semester'],['email','Email address'],
                 ...profileFields,['joined','Registered on']];
 modal(s.name, '<details><summary>Student information</summary><dl>'+fields.map(([key,label])=>`<dt>${label}</dt><dd>${esc(s[key] || '—')}</dd>`).join('')+'</dl></details><h3 class="mt-3">Attendance history</h3><div id="student-history" role="status">Loading…</div>');
 const target=$('#student-history');
 api('attendance?student_id='+s.id).then(records=>{
   target.innerHTML=table(['Date','Class','Time','Arrival','Method'],records.map(r=>
     `<tr><td>${esc(r.day)}</td><td>${esc(r.class_name)}</td><td>${esc(r.time)}</td><td>${esc(r.arrival)}</td><td>${esc(r.method)}</td></tr>`),'No check-ins recorded for this student.');
 }).catch(err=>{target.textContent=err.message;});
}
function missingCheckins(){
 modal('Missing check-ins',`<label>Attendance date<input id="missing-date" type="date" value="${summary.date}" max="${summary.date}"></label>
 <p class="sub">Students registered by this date who had no check-in in any class.</p>
 <div id="missing-list" role="status"></div>`);
 const input=$('#missing-date'), target=$('#missing-list');
 let requestNumber=0;
 async function load(){
   const current=++requestNumber;
   if(!input.value || !input.validity.valid){target.textContent='Select today or an earlier date.';return;}
   target.textContent='Loading…';
   try{
     const missing=await api('attendance/missing?date='+encodeURIComponent(input.value));
     if(current!==requestNumber)return;
     target.innerHTML=`<p class="sub">${missing.length} students without a check-in</p>`+
       table(['Student','Department','Semester'],missing.map(r=>
         `<tr><td>${person(r)}</td><td>${esc(r.department)}</td><td>${esc(r.semester)}</td></tr>`),'No missing check-ins for this date.');
   }catch(err){if(current===requestNumber)target.textContent=err.message;}
 }
 input.onchange=load;load();
}
function editStudent(s={}){
 const fields=[['name','Full name','text'],['roll','Roll number','text'],['department','Department','text'],['semester','Semester','number'],['email','Email address','email']].map(([key,label,type])=>
 `<label>${label}<input required name="${key}" type="${type}" ${type==='number'?'min="1" max="12"':'maxlength="'+(key==='email'?254:100)+'"'} value="${esc(s[key])}"></label>`).join('');
 const optional = profileFields.map(([key,label,type,limit])=>
   `<label>${label}<input name="${key}" type="${type}" maxlength="${limit}" value="${esc(s[key])}"></label>`).join('');
 const details = `<details class="wide"><summary>Additional student information (optional)</summary><div class="gridform">${optional}</div></details>`;
 form(s.id?'Edit student':'Register student',fields+details+`<label class="wide"><input type="checkbox" name="consent" ${s.consent?'checked':''}> The student explicitly consents to local face capture and recognition for attendance.</label><p class="wide sub">Withdrawing consent erases this student’s samples and the shared model. Retrain for remaining participants.</p>`,async f=>{
 const data=Object.fromEntries(f);data.consent=f.has('consent');const saved=await api('students'+(s.id?'/'+s.id:''),s.id?'PATCH':'POST',data);
 if (!s.id && data.consent) return () => registrationCapture(saved);
 });
 if (!s.id) {
   const box = $('#entry [name=consent]');
   box.onchange = () => $('#entry button').textContent = box.checked ? 'Save and capture face' : 'Save';
 }
}
async function registrationCapture(student) {
 const dialog = $('#dialog');
 $('#modal-title').textContent = 'Record face for ' + student.name;
 $('#modal-body').innerHTML = `<p>Student saved. Face the camera and turn slightly between samples.</p>
 <div class="camera"><video id="video" autoplay playsinline muted></video></div>
 <p id="scan-status" class="sub" role="status">Waiting for camera permission…</p>
 <div class="tools"><button id="retry" hidden>Retry capture</button><button id="finish">Finish later</button></div>`;
 const retry = $('#retry'), finish = $('#finish'), status = $('#scan-status');
 let samplesReady = false;
 dialog.addEventListener('close', () => { stopCamera(); $('#modal-body').replaceChildren(); render(); }, {once:true});
 finish.onclick = () => dialog.close();
 async function captureAndTrain() {
   retry.hidden = true;
   try {
     if (!samplesReady) samplesReady = Boolean(await startCamera(true, student.id));
     if (!dialog.open || !status.isConnected) return;
     if (samplesReady) {
       status.textContent = 'Samples saved. Training the face model…';
       await api('model/train','POST');
       status.textContent = 'Face recorded. This student is ready for attendance.';
       finish.textContent = 'Done';
       return;
     }
   } catch (err) { status.textContent = err.message; }
   retry.textContent = samplesReady ? 'Retry training' : 'Retry capture';
   retry.hidden = false;
 }
 retry.onclick = captureAndTrain;
 await captureAndTrain();
}
function classOptions(){
 return summary.classes.map(c=>`<option value="${c.id}">${esc(c.name)}${c.start_time?' · '+esc(c.start_time):''}</option>`).join('');
}
function importRoster(){
 const template = 'data:text/csv;charset=utf-8,'+encodeURIComponent('name,roll,department,semester,email\\n');
 form('Import students',`<p class="wide">Upload a UTF-8 CSV or the first worksheet of an Excel workbook. Each student needs a unique roll number. Face consent is collected individually after import.</p>
 <a class="wide" download="student-template.csv" href="${template}">Download CSV template</a>
 <label class="wide">Student file<input type="file" required name="file" accept=".csv,.xlsx"></label>`,async fields=>{
   const result=await api('students/import','POST',fields);
   return async()=>{$('#dialog').close();await render();notice(result.imported+' students imported.');};
 });
}
function manual(){
 if(!roster.length){notice('Register a student first.');return;}
 form('Manual check-in',`<label class="wide">Student<select name="student">${roster.map(s=>`<option value="${s.id}">${esc(s.name)} · ${esc(s.roll)}</option>`).join('')}</select></label><label class="wide">Class<select name="class_id">${classOptions()}</select></label><label class="wide">Arrival time<input type="time" name="time"></label><label class="wide">Attendance date<input required name="date" type="date" value="${summary.date}" max="${summary.date}"></label>`,async f=>{
 const r=await api('attendance','POST',{student_id:Number(f.get('student')),date:f.get('date'),class_id:Number(f.get('class_id')),time:f.get('time')});if(!r.recorded)throw Error('This student already has attendance for this class on that date.');
 });
}
function stopCamera(){cameraRun++;stream?.getTracks().forEach(t=>t.stop());stream=null;if($('#video'))$('#video').srcObject=null;}
function scanner(){
 const options=roster.filter(s=>s.consent).map(s=>`<option value="${s.id}">${esc(s.name)} · ${esc(s.roll)} (${s.samples} samples)</option>`).join('');
 $('#content').innerHTML=heading('Face scanner',demo?'Read-only preview using synthetic attendance records.':'Scan one consenting student at a time.')+
 `<div class="scan-layout"><section class="cardx"><div class="camera"><canvas class="face-art" aria-hidden="true"></canvas><video id="video" autoplay playsinline muted></video></div><p id="scan-status" class="sub" role="status">${demo?'Camera disabled in demo mode.':'Camera is off.'}</p></section><section class="cardx"><p class="overline">SCANNER CONTROLS</p><h2>Attendance scan</h2><p class="sub">Matches record one check-in per student, class and day.</p>${demo?'':('<label>Class<select id="scan-class">'+classOptions()+'</select></label><label>Scan mode<select id="scan-mode"><option value="continuous">Continuous attendance</option><option value="single">Stop after one recognized student</option></select></label><div class="tools">'+action('scan','Start scan','primary')+action('stop','Stop')+'</div>')}<hr><h2>Face enrollment</h2><p class="sub">Capture at least five samples per student with slight changes in angle, then train the model.</p>${demo?'':`<label>Consenting student<select id="subject"><option value="">Select student</option>${options}</select></label><div class="tools">${action('capture','Capture samples')}${action('train','Train model')}</div>`}</section></div>`;
 drawFace($('.face-art'));
 if ($('#subject') && enrollmentStudent) {
   $('#subject').value = enrollmentStudent;
   enrollmentStudent = '';
   document.querySelector('[data-action=capture]').focus();
 }
 if($('#scan-class'))$('#scan-class').onchange=()=>{stopCamera();$('#scan-status').textContent='Class changed. Start a new scan.';};
 if($('#subject'))$('#subject').onchange=()=>{stopCamera();$('#scan-status').textContent='Camera is off.';};
}
async function startCamera(enroll, registrationId){
 stopCamera();const token=cameraRun, sid=registrationId || $('#subject').value,video=$('#video'),status=$('#scan-status');
 const scanClass = enroll ? null : $('#scan-class').value;
 if(enroll&&!sid)throw Error('Select a consenting student.');
 if(!navigator.mediaDevices?.getUserMedia)throw Error('Open this workspace on localhost to use the camera.');
 try{
 if (!enroll) {
   status.textContent='Checking face model…';
   // Earlier servers validate model readiness on the recognition request itself.
   const model=await api('model/status').catch(err=>{
     if(err.status===404)return {ready:true};
     throw err;
   });
   if(token!==cameraRun)return;
   if(!model.ready){status.textContent='Train the face model before starting attendance.';return;}
 }
 const camera=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:640},height:{ideal:480}},audio:false});
 if(token!==cameraRun){camera.getTracks().forEach(t=>t.stop());return;}
 stream=camera;video.srcObject=camera;await video.play();
 status.textContent=enroll?'Capturing samples…':'Scanning…';
 const canvas=document.createElement('canvas');let captured=0;
 while(token===cameraRun){
 canvas.width=640;canvas.height=Math.round(640*video.videoHeight/video.videoWidth);
 canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height);
 const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.85));
 if(token!==cameraRun)break;
 try{const r=await api(enroll?'students/'+sid+'/samples':'recognize?class_id='+encodeURIComponent(scanClass),'POST',blob);
 if(token!==cameraRun)break;
 status.textContent=enroll?`${r.samples} samples saved. Vary the angle slightly.`:r.matched?`${r.name} · ${r.roll} · ${r.recorded?'Checked in':'Already checked in for this class'} · ${r.arrival}`:'Unknown face. No attendance recorded.';
 if(!enroll && r.matched && $('#scan-mode').value==='single'){
   stopCamera();status.textContent+=' · Camera off.';return;
 }
 if(enroll && (++captured>=8||r.samples>=30)){stopCamera();if(registrationId)return r.samples;roster=await api('students');if(view==='Face scanner'){scanner();$('#scan-status').textContent=`${r.samples} samples saved. Train the model to use them.`;}break;}
 }catch(err){
   if(token!==cameraRun)break;
   const transient=err instanceof TypeError || err.status>=500 || err.status===429;
   if(err.status===400){status.textContent=err.message;}
   else if(!enroll && transient){status.textContent='Connection interrupted. Retrying attendance scan…';}
   else{stopCamera();status.textContent=err.message;break;}
 }
 await new Promise(resolve=>setTimeout(resolve,850));
 }
 }catch(err){if(token!==cameraRun)return;stopCamera();status.textContent=err.name==='NotAllowedError'?'Permission denied. Allow the camera in browser site settings and macOS Privacy & Security.':err.name==='NotFoundError'?'No camera found. Connect a webcam or use manual check-in.':err.message;}
}
async function render(){
 const id=++pageRun;stopCamera();chart?.destroy();chart=null;
 view=decodeURIComponent(location.hash.slice(1))||'Overview';if(!pages.includes(view))view='Overview';
 $('#crumb').textContent=view;document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===view));
 $('#content').innerHTML='<div class="loading">Loading workspace…</div>';
 try{
 const data=await Promise.all([api('dashboard'),api('students'),['Overview','Attendance','Database'].includes(view)?api('attendance'):Promise.resolve([])]);
 if(id!==pageRun)return;[summary,roster,rows]=data;
 ({Overview:overview,Students:directory,Database:databasePage,Attendance:historyPage,'Face scanner':scanner})[view]();
 }catch(err){if(id===pageRun)$('#content').textContent=err.message;}
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('button');if(!b)return;
 if(b.dataset.page){location.hash=b.dataset.page;return;}
 if(!b.dataset.action)return;
 const [cmd,key]=b.dataset.action.split(':');
 try{
 switch(cmd){
 case 'chart':plot(key);break;
 case 'scanner':location.hash='Face scanner';break;
 case 'history':location.hash='Attendance';break;
 case 'newclass':
   form('Add class','<label class="wide">Class or subject name<input name="name" required maxlength="100"></label><label class="wide">Start time<input type="time" name="start_time" required></label>',async f=>{await api('classes','POST',Object.fromEntries(f));});
   break;
 case 'import':importRoster();break;
 case 'add':editStudent();break;
 case 'missing':missingCheckins();break;
 case 'profile':showProfile(roster.find(s=>s.id===Number(key)));break;
 case 'edit':editStudent(roster.find(s=>s.id===Number(key)));break;
 case 'enroll':enrollmentStudent=key;location.hash='Face scanner';break;
 case 'password':
   form('Change password',
     '<label class="wide">Current password<input name="current" type="password" autocomplete="current-password" required></label>'+
     '<label class="wide">New password (at least 5 characters, starting with a capital letter and including a symbol such as ! or @)<input name="new" type="password" autocomplete="new-password" required minlength="5"></label>'+
     '<label class="wide">Confirm new password<input name="confirmation" type="password" autocomplete="new-password" required></label>'+
     '<p class="wide sub">After saving, sign in with your new password.</p>',
     async fields=>{
       await api('account/password','POST',Object.fromEntries(fields));
       return () => location.replace('/login');
     });
   break;
 case 'manual':manual();break;
 case 'delete':case 'correct':
 if(confirm(cmd==='delete'?'Delete this student, their facial data and attendance records?':'Remove this check-in? Use Manual check-in to record the correct student or date.')){
 await api((cmd==='delete'?'students/':'attendance/')+key,'DELETE');await render();notice('Record removed.');}break;
 case 'scan':case 'capture':await startCamera(cmd==='capture');break;
 case 'stop':stopCamera();$('#scan-status').textContent='Camera is off.';break;
 case 'train':stopCamera();b.disabled=true;$('#scan-status').textContent='Training model…';try{const r=await api('model/train','POST');$('#scan-status').textContent=`Trained on ${r.samples} samples from ${r.students} students.`;}catch(err){$('#scan-status').textContent=err.message;}finally{b.disabled=false;}break;
 }
 }catch(err){notice(err.message);}
});
$('#dismiss').onclick=()=>$('#dialog').close();
document.body.classList.toggle('dark',localStorage.getItem('theme')==='dark');
$('#theme').onclick=()=>{const dark=document.body.classList.toggle('dark');localStorage.setItem('theme',dark?'dark':'light');if(chart)plot(document.querySelector('.seg .on').textContent);};
window.addEventListener('hashchange',render);window.addEventListener('pagehide',stopCamera);render();
""",

'static/js/art.js': """// A procedural point-cloud illustration. These coordinates contain no face samples.
function drawFace(canvas) {
  const ctx = canvas.getContext('2d'), w = canvas.width = 420, h = canvas.height = 275;
  ctx.clearRect(0, 0, w, h);
  for (let lat = -1.42; lat < 1.47; lat += .056) {
    for (let lon = -1.65; lon < 1.65; lon += .067) {
      const y = Math.sin(lat), x = Math.cos(lat)*Math.sin(lon)*(y > 0 ? 1-.22*y : 1);
      let z = Math.cos(lat)*Math.cos(lon);
      const bump = (cx, cy, a, b) => Math.exp(-((x-cx)**2/a + (y-cy)**2/b));
      z += .43*bump(0,.08,.013,.10) - .21*(bump(-.35,-.14,.035,.015)+bump(.35,-.14,.035,.015)) + .12*bump(0,.44,.09,.006);
      const px = 216+83*(x*.9+z*.43), py=136+116*y-4*z;
      ctx.fillStyle = 'rgba(128,244,214,'+Math.max(.12,.2+.66*z)+')';
      ctx.beginPath(); ctx.arc(px,py,.65+.5*Math.max(0,z),0,Math.PI*2); ctx.fill();
    }
  }
  ctx.strokeStyle='#7ae5c8';ctx.lineWidth=1.5;
  for (const [x,y,s,t] of [[123,30,1,1],[322,30,-1,1],[123,247,1,-1],[322,247,-1,-1]]) {
    ctx.beginPath();ctx.moveTo(x+s*18,y);ctx.lineTo(x,y);ctx.lineTo(x,y+t*18);ctx.stroke();
  }
}
document.querySelectorAll('.face-art').forEach(drawFace);
""",

'static/vendor/Bootstrap-LICENSE.txt': """The MIT License (MIT)

Copyright (c) 2011-2024 The Bootstrap Authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
""",

'static/vendor/Chart-LICENSE.md': """The MIT License (MIT)

Copyright (c) 2014-2024 Chart.js Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
""",

'templates/base.html': """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="csrf" content="{{ csrf }}"><title>{% block title %}FaceTrack AI{% endblock %}</title><link rel="stylesheet" href="/static/vendor/bootstrap.min.css"><link rel="stylesheet" href="/static/css/app.css"><script defer src="/static/js/art.js"></script></head>
<body data-demo="{{ 'yes' if demo else 'no' }}">{% block content %}{% endblock %}</body></html>
""",

'templates/index.html': """{% extends 'base.html' %}{% block content %}
<div class="shell"><aside><div class="brand"><b class="brand-icon">⌗</b>FaceTrack <small>AI</small></div><p class="nav-label">WORKSPACE</p><nav aria-label="Workspace"><button data-page="Overview"><i data-icon="grid"></i>Overview</button><button data-page="Students"><i data-icon="users"></i>Students</button><button data-page="Attendance"><i data-icon="calendar"></i>Attendance</button><button data-page="Face scanner"><i data-icon="scan"></i>Face scanner</button><button data-page="Database"><i data-icon="grid"></i>Database</button></nav><div class="side-foot"><button id="theme"><i data-icon="moon"></i>Toggle theme</button>{% if not demo %}<button data-action="password">Change password</button><form method="post" action="/logout"><input type="hidden" name="csrf" value="{{ csrf }}"><button><i data-icon="exit"></i>Sign out</button></form>{% endif %}<div class="account"><span class="avatar">{{ ('D' if demo else session.username[:1])|upper }}</span><div><strong>{{ 'Demo workspace' if demo else session.username }}</strong><small>{{ 'Read-only access' if demo else 'Administrator' }}</small></div></div></div></aside>
<main><header><span>Workspace <b>/</b> <strong id="crumb">Overview</strong></span><span class="live"><em></em>{{ 'Synthetic demo' if demo else 'Local workspace' }}</span></header><div id="content"></div></main></div>
<dialog id="dialog"><div class="dialog-head"><h2 id="modal-title"></h2><button id="dismiss" aria-label="Close">×</button></div><div id="modal-body"></div></dialog><div id="notice" role="status"></div>
<script defer src="/static/vendor/chart.umd.js"></script><script defer src="/static/js/app.js"></script>
{% endblock %}
""",

'templates/login.html': """{% extends 'base.html' %}{% block title %}Sign in · FaceTrack AI{% endblock %}{% block content %}
<main class="login"><section class="login-art"><div class="brand"><b class="brand-icon">⌗</b>FaceTrack <small>AI</small></div><canvas class="face-art" aria-hidden="true"></canvas><h2>Attendance workspace</h2></section><section class="login-box"><p class="overline">ADMIN ACCESS</p><h1>Welcome back</h1><p>Sign in to manage your attendance workspace.</p><form method="post"><input type="hidden" name="csrf" value="{{ csrf }}"><label>Username<input name="username" autofocus required autocomplete="username"></label><label>Password<input type="password" required name="password" autocomplete="current-password"></label>{% if error %}<p role="alert">{{ error }}</p>{% endif %}<button class="primary">Sign in →</button></form></section></main>
{% endblock %}
""",

'tests/test_app.py': """import io
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from openpyxl import load_workbook
from werkzeug.security import generate_password_hash
from app import create_app
from database import db
from services.recognition import match
from services.training import add_sample, model_path, train


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = create_app(dict(TESTING=True, DATA_ROOT=self.root, DEMO=False))
        self.client = self.app.test_client()
        with self.app.app_context():
            db().execute('INSERT INTO admins(username,password_hash) VALUES(?,?)', ('admin',generate_password_hash('test credential')))
        self.client.get('/login')
        self.refresh_token()
        self.client.post('/login',data=dict(username='admin',password='test credential',csrf=self.token))
        self.client.get('/')
        self.refresh_token()
        self.profile = dict(name='Test Student',roll='FT01',department='Design',semester=2,email='test@example.invalid')

    def refresh_token(self):
        with self.client.session_transaction() as session:
            self.token = session['csrf']
        self.headers = {'X-CSRF-Token':self.token}

    def post(self, path, data):
        return self.client.post('/api/'+path,json=data,headers=self.headers)

    def enroll(self, consent=False):
        return self.post('students',self.profile | {'consent':consent}).json['id']

    def test_auth_csrf_logout(self):
        self.assertEqual(self.app.test_client().get('/api/students').status_code,401)
        self.assertEqual(self.client.post('/api/students',json=self.profile).status_code,403)
        self.client.post('/logout',headers=self.headers)
        self.assertEqual(self.client.get('/api/dashboard').status_code,401)

    def test_registration_validation_and_duplicate(self):
        self.enroll()
        self.assertEqual(self.post('students',self.profile).status_code,409)
        self.assertEqual(self.post('students',self.profile | {'semester':15}).status_code,400)
        self.assertEqual(self.post('students',self.profile | {'consent':'yes','roll':'FT02'}).status_code,400)
        self.assertEqual(len(self.client.get('/api/students').json),1)

    def test_class_attendance_and_arrivals(self):
        sid = self.enroll()
        class_ids = [self.post('classes', {'name':name,'start_time':'09:00'}).json['id']
                     for name in ['Math','Physics']]
        for cid, stamp, status in zip(class_ids,['09:00','09:01'],['On time','Late']):
            data = dict(student_id=sid, class_id=cid, time=stamp)
            result = self.post('attendance', data)
            self.assertEqual(result.status_code, 201)
            self.assertEqual(result.json['arrival'], status)
            again = self.post('attendance', data | {'time':'10:00'})
            self.assertEqual(again.json, dict(recorded=False,arrival=status))
        self.assertEqual(self.client.get('/api/dashboard').json['present'], 1)
        self.assertEqual(self.client.get('/api/students').json[0]['rate'], 100)
        self.assertEqual(self.client.get('/api/attendance?arrival=Late').json[0]['class_name'], 'Physics')
        report = self.client.get('/api/reports/csv?class_id='+str(class_ids[1])).data
        self.assertIn(b'Physics',report)
        self.assertNotIn(b'Math',report)

    def test_import_formats_and_atomicity(self):
        from openpyxl import Workbook
        def upload(data,name):
            return self.client.post('/api/students/import',data={'file':(io.BytesIO(data),name)},headers=self.headers)
        header = 'name,roll,department,semester,email'
        row = 'Ada,001,Design,2,ada@example.invalid'
        invalid = (header+'\\n'+row+'\\n'+row).encode()
        self.assertEqual(upload(invalid,'invalid.csv').status_code,400)
        self.assertEqual(self.client.get('/api/students').json,[])
        self.assertEqual(upload((header+'\\n'+row).encode(),'valid.csv').json['imported'],1)
        book=Workbook()
        book.active.append(header.split(','))
        book.active.append(['Bob','002','Design',2,'bob@example.invalid'])
        buffer=io.BytesIO()
        book.save(buffer)
        self.assertEqual(upload(buffer.getvalue(),'valid.xlsx').status_code,201)
        records=self.client.get('/api/students').json
        self.assertEqual([r['roll'] for r in records],['001','002'])
        self.assertFalse(any(r['consent'] for r in records))

    def test_legacy_checkin_migration(self):
        from database import initialize
        sid=self.enroll()
        with self.app.app_context():
            db().execute('DROP TABLE attendance')
            db().execute('CREATE TABLE attendance(id INTEGER PRIMARY KEY,student_id INTEGER,day TEXT,time TEXT,method TEXT,UNIQUE(student_id,day))')
            db().execute("INSERT INTO attendance VALUES(42,?,?,?,?)",(sid,date.today().isoformat(),'09:01:12','Manual'))
            initialize()
            initialize()
            row = db().execute('SELECT * FROM attendance').fetchone()
            self.assertEqual((row['id'],row['time'],row['class_id'],row['arrival']),(42,'09:01:12',1,'Unscheduled'))
            self.assertEqual(db().execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_missing_and_individual_history(self):
        first = self.enroll()
        other = self.post('students', self.profile | {'roll':'OTHER'}).json['id']
        self.assertEqual(len(self.client.get('/api/attendance/missing').json), 2)
        cid = self.post('classes', {'name':'Lab','start_time':'08:00'}).json['id']
        for class_id in [1,cid]:
            self.post('attendance', {'student_id':first,'class_id':class_id})
        self.assertEqual([r['roll'] for r in self.client.get('/api/attendance/missing').json], ['OTHER'])
        self.assertEqual(len(self.client.get(f'/api/attendance?student_id={first}').json), 2)
        self.assertEqual(self.client.get(f'/api/attendance?student_id={other}').json, [])
        self.assertEqual(self.client.get('/api/attendance/missing?date=2001-01-01').json, [])
        self.assertEqual(self.client.get('/api/attendance/missing?date=invalid').status_code, 400)

    def test_student_profile(self):
        data = self.profile | dict(section='A', program='BSc', academic_year='2026–27',
                                   phone='+91 90000 00000', birth_date='2005-01-01',
                                   address='Example Road', guardian_name='Example Guardian', guardian_phone='9000000001')
        result = self.post('students', data)
        self.assertEqual(result.status_code, 201)
        url = '/api/students/' + str(result.json['id'])
        changed = self.client.patch(url, json={'section':'B'}, headers=self.headers)
        self.assertEqual(changed.json['phone'], data['phone'])
        self.assertEqual(changed.json['section'], 'B')
        self.assertEqual(self.client.patch(url,json={'birth_date':'2999-01-01'},headers=self.headers).status_code, 400)
        self.assertEqual(self.client.patch(url,json={'phone':'abc'},headers=self.headers).status_code, 400)
        self.assertEqual(self.client.get('/api/students').json[0]['guardian_name'], 'Example Guardian')
        self.client.delete(url,headers=self.headers)
        with self.app.app_context():
            self.assertEqual(db().execute('SELECT count(*) FROM student_profiles').fetchone()[0], 0)

    def test_long_password(self):
        password = 'X' * 2048 + '!'
        data = dict(current='test credential', new=password, confirmation=password)
        self.assertEqual(self.post('account/password', data).status_code, 204)

    def test_change_password(self):
        password = 'Abcd!'
        data = dict(current='test credential', new=password, confirmation=password)
        self.assertEqual(self.post('account/password', data | {'new':'Abcde','confirmation':'Abcde'}).status_code, 400)
        self.assertEqual(self.post('account/password', data | {'new':'aBcd!','confirmation':'aBcd!'}).status_code, 400)
        self.assertEqual(self.post('account/password', data | {'current':'wrong'}).status_code, 403)
        self.assertEqual(self.post('account/password', data | {'confirmation':'different'}).status_code, 400)
        self.assertEqual(self.post('account/password', data | {'new':'abc!','confirmation':'abc!'}).status_code, 400)
        self.assertEqual(self.post('account/password', data).status_code, 204)
        self.assertEqual(self.client.get('/api/dashboard').status_code, 401)
        self.client.get('/login')
        self.refresh_token()
        for candidate, expected in [('test credential',401), (password,302)]:
            result = self.client.post('/login', data=dict(username='admin', password=candidate, csrf=self.token))
            self.assertEqual(result.status_code, expected)

    def test_attendance_reports_and_correction(self):
        sid = self.enroll()
        self.assertEqual(self.post('attendance',{'student_id':sid}).status_code,201)
        self.assertFalse(self.post('attendance',{'student_id':sid}).json['recorded'])
        self.assertEqual(self.post('attendance',{'student_id':sid,'date':'1900-01-01'}).status_code,400)
        result = self.client.get('/api/attendance?department=Design&q=ft01&semester=2').json
        self.assertEqual(len(result),1)
        self.assertEqual(self.client.get('/api/dashboard').json['rate'],100)
        self.assertEqual(self.client.get('/api/students').json[0]['rate'],100)
        self.assertEqual(self.client.get('/api/attendance?q=unknown').json,[])
        self.assertIn(b'FT01',self.client.get('/api/reports/csv').data)
        book=load_workbook(io.BytesIO(self.client.get('/api/reports/xlsx').data))
        self.assertEqual(book.active['B2'].value,'FT01')
        self.client.delete('/api/attendance/'+str(result[0]['id']),headers=self.headers)
        self.assertEqual(self.client.get('/api/dashboard').json['absent'],1)

    def test_consent_and_frame_validation(self):
        sid=self.enroll()
        url=f'/api/students/{sid}/samples'
        self.assertEqual(self.client.post(url,data=b'jpg',headers=self.headers).status_code,403)
        self.client.patch(f'/api/students/{sid}',json={'consent':True},headers=self.headers)
        for frame in [b'broken',cv2.imencode('.jpg',np.zeros((200,200),np.uint8))[1].tobytes()]:
            self.assertEqual(self.client.post(url,data=frame,headers=self.headers).status_code,400)
        self.assertEqual(self.post('model/train',{}).status_code,409)

    def test_lbph_and_withdrawal(self):
        # Synthetic textures exercise the actual LBPH library without collecting faces.
        sid = self.enroll(True)
        rng=np.random.default_rng(17)
        texture=rng.integers(0,255,(128,128),dtype=np.uint8)
        with self.app.app_context():
            for i in range(5):
                add_sample(sid,np.roll(texture,i,axis=0))
            self.assertEqual(train()['samples'],5)
            self.assertEqual(match(texture)['id'],sid)
            self.app.config['THRESHOLD']=0.01
            self.assertIsNone(match(np.zeros_like(texture)))
        with patch('routes.api.face_crop',return_value=texture):
            self.assertTrue(self.client.post('/api/recognize',data=b'test',headers=self.headers).json['recorded'])
            self.assertFalse(self.client.post('/api/recognize',data=b'test',headers=self.headers).json['recorded'])
        self.client.patch(f'/api/students/{sid}',json={'consent':False},headers=self.headers)
        self.assertFalse((self.root/'dataset'/str(sid)).exists())
        with self.app.app_context():
            self.assertFalse(model_path().exists())
        self.client.delete(f'/api/students/{sid}',headers=self.headers)
        self.assertEqual(self.client.get('/api/attendance').json,[])

    def test_demo_is_read_only_and_isolated(self):
        self.enroll()
        app=create_app(dict(DATA_ROOT=self.root,DEMO=True,TESTING=True))
        client=app.test_client()
        self.assertEqual(client.get('/api/dashboard').json['total'],24)
        self.assertEqual(client.post('/api/model/train').status_code,403)
        self.assertEqual(len(self.client.get('/api/students').json),1)
        app.extensions['demo_dir'].cleanup()


if __name__=='__main__':
    unittest.main()
""",

}

# Compressed upstream libraries keep the single-file download small and offline-capable.
VENDOR = {
'static/vendor/chart.umd.js': (
    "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"
),
'static/vendor/bootstrap.min.css': (
    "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"
    "etF321/SbjkM3eOi358dvQNhuIOr"
),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--install', action='store_true', help='Install dependencies into the current Python environment')
    mode.add_argument('--face-preview', action='store_true', help='Open the native webcam face detection preview')
    mode.add_argument('--demo', action='store_true', help='Use read-only synthetic records')
    mode.add_argument('--test', action='store_true', help='Run the included workflow tests')
    parser.add_argument('--port', type=int, default=5050)
    args = parser.parse_args()
    if args.install:
        packages = SOURCES['requirements.txt'].splitlines()
        return subprocess.call([sys.executable, '-m', 'pip', 'install', *packages])

    with tempfile.TemporaryDirectory(prefix='facetrack-source-') as temp:
        root = Path(temp)
        for name, content in SOURCES.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
        for name, data in VENDOR.items():
            (root / name).write_bytes(zlib.decompress(base64.b64decode(data)))
        sys.path.insert(0, str(root))
        try:
            if args.face_preview:
                from face_preview import preview
                return preview()
            from app import create_app
            from database import db
            from waitress import serve
        except ImportError as error:
            print(f'Cannot load a dependency: {error}. Use Python 3.12 and run FaceTrackAI.py --install.', file=sys.stderr)
            return 1
        if args.test:
            suite = unittest.defaultTestLoader.discover(str(root / 'tests'))
            return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1

        data_dir = Path(__file__).resolve().parent / 'FaceTrack-data'
        app = create_app(dict(DATA_ROOT=data_dir, DEMO=args.demo))
        if not args.demo:
            with app.app_context():
                if not db().execute('SELECT 1 FROM admins LIMIT 1').fetchone():
                    print('First launch: create your administrator account. Use a password of 5 or more characters starting with a capital letter and including a symbol such as ! or @.')
                    app.cli.main(args=['create-admin'], standalone_mode=False)
        print(f'Open http://127.0.0.1:{args.port} in your browser. Press Ctrl+C to stop.', flush=True)
        serve(app, host='127.0.0.1', port=args.port)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
