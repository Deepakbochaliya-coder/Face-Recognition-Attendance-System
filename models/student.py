import re
from datetime import date
from werkzeug.exceptions import BadRequest, NotFound
from database import db

FIELDS = ('name', 'roll', 'department', 'semester', 'email')
PROFILE_LIMITS = dict(program=100, section=50, academic_year=30, phone=32,
                      birth_date=10, address=500, guardian_name=100, guardian_phone=32)
PROFILE_COLUMNS = ', '.join(PROFILE_LIMITS)
SELECT = f"""SELECT s.*, {PROFILE_COLUMNS}, COALESCE((SELECT granted FROM consent WHERE student_id=s.id ORDER BY id DESC LIMIT 1),0) AS consent
            FROM students s LEFT JOIN student_profiles p ON p.student_id=s.id"""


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
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', values[-1]):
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
