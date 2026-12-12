from datetime import date, datetime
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
        frame[col] = frame[col].map(lambda v: "'" + v if v.lstrip().startswith(('=', '+', '-', '@')) or v.startswith(('\r','\n','\t')) else v)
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
