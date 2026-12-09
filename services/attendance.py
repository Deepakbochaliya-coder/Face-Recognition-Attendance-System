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


def record(sid, day, method):
    s = student(sid)
    day = checked_day(day)
    if day < s['joined']:
        raise BadRequest("This date is before registration.")
    result = db().execute("""INSERT INTO attendance(student_id,day,time,method) VALUES(?,?,?,?)
                             ON CONFLICT(student_id,day) DO NOTHING""",
                          (sid, day, datetime.now().strftime('%H:%M:%S'), method))
    return bool(result.rowcount)


def history(args):
    where, params = [], []
    for key, column in [('date','a.day'), ('department','s.department'), ('semester','s.semester')]:
        if args.get(key):
            where.append(column + '=?')
            params.append(args[key])
    if args.get('q'):
        where.append('(instr(lower(s.name),lower(?)) OR instr(lower(s.roll),lower(?)))')
        params.extend([args['q']] * 2)
    sql = """SELECT a.id,s.id student_id,s.name,s.roll,s.department,s.semester,a.day,a.time,a.method
             FROM attendance a JOIN students s ON s.id=a.student_id"""
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    return [dict(r) for r in db().execute(sql + ' ORDER BY a.day DESC,a.time DESC,a.id DESC', params)]


def stats():
    today = date.today()
    roster = [r[0] for r in db().execute("SELECT joined FROM students")]
    counts = dict(db().execute("SELECT day,count(*) FROM attendance GROUP BY day"))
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
    return dict(total=total, present=present, absent=total-present, rate=round(100*present/total,1) if total else 0,
                series=series, date=today.isoformat())
