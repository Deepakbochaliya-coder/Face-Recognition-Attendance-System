import re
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
    result = db().execute("""INSERT INTO attendance(student_id,day,time,method,class_id,arrival) VALUES(?,?,?,?,?,?)
                             ON CONFLICT(student_id,day,class_id) DO NOTHING""",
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
    sql = """SELECT a.id,s.id student_id,s.name,s.roll,s.department,s.semester,a.day,a.time,a.method,a.class_id,c.name class_name,a.arrival
             FROM attendance a JOIN classes c ON c.id=a.class_id JOIN students s ON s.id=a.student_id"""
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
    rows = db().execute("""SELECT s.name,s.roll,s.department,s.semester FROM students s
                           WHERE s.joined <= ? AND NOT EXISTS (
                               SELECT 1 FROM attendance a WHERE a.student_id=s.id AND a.day=?)
                           ORDER BY s.name COLLATE NOCASE,s.roll""", (day, day))
    return [dict(row) for row in rows]
