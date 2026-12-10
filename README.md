# FaceTrack AI — Smart Attendance Management System

FaceTrack records daily student attendance through a browser camera connected to a local Flask server. An administrator can also enter attendance manually, correct mistakes and export reports. A separate read-only demo generates fictional students and attendance history.

## Run on your Mac

Use Python 3.12. This project was tested on an Apple Silicon Mac with that interpreter. On Intel, use a native Python 3.12 installation and a macOS version supported by the dependency wheels. Intel hardware was not tested.

From the project directory in the VS Code terminal, activate the installed environment:

```sh
source .venv/bin/activate
```

For a fresh checkout, create the environment first:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

**Private workspace.** Create your own administrator once. The command prompts for a username and a password of at least 5 characters starting with a capital letter and including a symbol such as ! or @. Password entry is hidden. Database tables and the local session-signing secret are created automatically.

```sh
flask --app app create-admin
python app.py
```

Open [the private workspace](http://127.0.0.1:5050). Keep this terminal open. Press Control-C to stop it. For VS Code debugging, select the interpreter at `.venv/bin/python`.

**Synthetic demo.** Launch this in a separate activated terminal. It needs no login and can run alongside the private app.

```sh
FACETRACK_DEMO=1 waitress-serve --listen=127.0.0.1:5051 --call app:create_app
```

Open [the demo dashboard](http://127.0.0.1:5051). Each launch generates 24 fictional students in a temporary directory. Dashboard navigation, search, charts, reports and theme switching work. The server rejects every write request and disables camera access.

## Use the private workspace

1. Open **Students → Register student**. Enter their name, unique roll number, department, semester and email. Leave consent unchecked for manual-only attendance. Check it only after the participant agrees to local facial capture and recognition for attendance.
2. For manual attendance, choose **Manual check-in**, select the student and choose a date on or after registration. Select the class and optionally enter the actual arrival time. Duplicate check-ins in the same class leave the original timestamp intact.
3. For facial enrollment, open **Face scanner**, choose a consenting student and click **Capture samples**. Allow the browser to use the camera. Keep only that student in view and vary their angle slightly. One capture session saves up to eight samples, with a maximum of 30 per student. **Train model** includes consenting students with at least five samples.
4. Click **Start scan** and have one consenting student face the camera. The scanner shows the matched name, roll number and whether the check-in is new. **Stop** releases the camera. Leaving the scanner also releases it.
5. Use **Attendance** to search, filter and download the current selection as CSV or Excel. To correct a false match, remove the incorrect check-in, then use **Manual check-in** for the correct student and date. Manual entries default to the server time of entry. For a scheduled class on a past date, enter the actual arrival time.
6. In **Students → Edit**, clear consent and save to erase that student's face crops and invalidate the shared trained model. Earlier attendance remains available. Retrain for the remaining participants. Deleting a student also removes their attendance and consent history.
7. If the browser denies access, check its site permissions and **System Settings → Privacy & Security → Camera** for that browser, then reload. If no camera is available, use manual check-in.

## Dashboard calculations

Present means a currently registered student has a check-in dated today in the server's local timezone. Absent is the remainder of the current roster. A student's percentage uses tracked attendance days on or after registration. A tracked day is a distinct date with a surviving attendance record, plus today. A historical school day with zero recorded attendance cannot be inferred from these data. Removing the last check-in for a past day removes that date from the denominator.

Daily charts show seven days, weekly charts six Monday-based weeks, and monthly charts six calendar months. Each rate divides recorded check-ins by eligible student-days in the bucket. Empty buckets display zero. The individual rate appears in Students.

## Architecture and files

```mermaid
flowchart LR
    Browser["Browser · HTML, Bootstrap, JS, Chart.js"] -->|Session and CSRF token| Flask
    Camera["Browser webcam"] -->|Local JPEG frames| Flask
    Flask -->|Validate and normalize| Detector["OpenCV Haar detector"]
    Detector -->|With enrollment consent| Samples["Private face crops"]
    Samples --> Trainer["LBPH training"]
    Trainer --> Model["Private model"]
    Detector --> Matcher["LBPH matching"]
    Model --> Matcher
    Matcher --> Attendance["Attendance service"]
    Flask -->|Manual check-in| Attendance
    Attendance --> SQLite
    Flask --> SQLite
    SQLite --> Reports["Pandas CSV / Excel"]
```

| Path | Role |
| --- | --- |
| `app.py` | Application factory, initialization, login, session and CSRF checks, demo isolation and administrator CLI |
| `config.py`, `.env.example` | Local settings, upload size limit, demo mode and LBPH distance threshold |
| `database.py` | SQLite schema, per-request connections, foreign keys and write transactions |
| `models/student.py` | Student queries, latest consent state and registration validation |
| `routes/api.py` | REST endpoints, enrollments, reports and correction handling |
| `services/detection.py` | Checks JPEG size, detects one face and produces a normalized grayscale crop |
| `services/training.py` | Saves crops, trains LBPH, replaces the model and removes biometric data |
| `services/recognition.py` | Predicts a student ID, applies the distance threshold and checks current consent |
| `services/attendance.py` | Duplicate-safe check-ins, filters, statistics and chart aggregation |
| `services/demo.py` | Seeds synthetic students and attendance records |
| `templates/` | Shared HTML, private login and dashboard shell |
| `static/js/app.js`, `static/js/art.js` | Navigation, forms, live capture, charts and procedural scanner illustration |
| `static/css/`, `static/vendor/` | Responsive themes, offline Bootstrap CSS, Chart.js and their upstream licenses |
| `dataset/<student_id>/`, `trained_models/` | Private normalized face crops and the trained LBPH model |
| `instance/` | Local database and session-signing secret |
| `tests/test_app.py` | Automated workflow, security, export and model tests |
| `requirements.txt`, `.gitignore` | Python dependencies and exclusions for local/private data |
| `PORTFOLIO.md` | Repository description, CV bullets and 20 interview questions with answers |

### Database schema

| Table | Key columns and constraints |
| --- | --- |
| admins | Primary key id, unique username, salted password hash |
| students | Primary key id, unique case-insensitive roll, name, department, semester (1–12), email, joined date |
| classes | Class ID, unique subject name, local start time |
| student_profiles | Optional student details linked by student ID |
| consent | Primary key id, student foreign key, granted flag, change timestamp. Latest entry determines current consent |
| attendance | Primary key id, student foreign key, day, time, method. Unique combination of student, class and day |

Student foreign keys cascade on deletion. Parameterized SQL binds submitted values separately from SQL text. A write transaction serializes recognition against consent changes.

## REST API

The private API authenticates using the Flask session cookie. Sign in through the login page. For writes, send the token from the current page's `meta[name=csrf]` as `X-CSRF-Token`. Use JSON unless the row below specifies a JPEG. Dates use YYYY-MM-DD. JSON errors have an `error` field.

| Method and path | Input | Success |
| --- | --- | --- |
| POST /api/students | name, roll, department, semester, email, optional boolean consent (defaults false) | 201 student |
| GET /api/students | None | 200 array with attendance rate, consent and sample count |
| PATCH /api/students/{id} | Any editable registration fields | 200 updated student |
| DELETE /api/students/{id} | None | 204 |
| POST /api/students/{id}/samples | Raw image/jpeg, exactly one detectable face | 201 current sample count |
| POST /api/model/train | None | 200 student and sample counts |
| POST /api/recognize | Raw image/jpeg | 200 matched flag, plus name, roll and recorded flag on a match |
| POST /api/attendance | Integer student_id, optional date (defaults to today), class_id and arrival time (time, HH:MM) | 201 new or 200 existing, with recorded flag |
| DELETE /api/attendance/{id} | Attendance record ID | 204 |
| GET /api/attendance | Optional q (name/roll), date, department, semester | 200 newest-first array |
| GET /api/dashboard | None | 200 totals, attendance rate, date and daily/weekly/monthly series |
| GET /api/reports/csv or /api/reports/xlsx | Same filters as attendance history, including class_id and arrival | 200 downloadable file |

Typical errors include 400 for invalid inputs, 401 for an unauthenticated API read, 403 for missing consent, invalid CSRF or demo writes, 404 for an unknown record, 409 for duplicate rolls or unavailable training data, and 413 for an oversized request. Maximum request size is 2 MiB and maximum frame dimension is 1600 pixels.

Example from the signed-in browser's developer console, after registering student ID 1:

```js
const response = await fetch('/api/attendance', {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    'X-CSRF-Token': document.querySelector('meta[name=csrf]').content
  },
  body: JSON.stringify({student_id: 1})
});
console.log(await response.json());
```

## Privacy, recognition limits and deployment

The local app uses the browser's camera and submits frames only to its own Flask origin. Keep private mode bound to 127.0.0.1 on the same Mac. Face crops and the model stay outside the web static directory in owner-only directories. The application does not encrypt the database or biometric files itself. Protect the Mac account and any backups. Consent withdrawal removes active files; backups require separate handling.

Haar detection needs a sufficiently large frontal face. LBPH compares texture histograms. Lighting, pose, camera differences, look-alikes and small training sets can produce false matches and missed matches. The output distance is not a confidence percentage. Lowering FACETRACK_THRESHOLD in .env makes acceptance stricter; restart after changing it. The default of 55 is a starting value. No measured identity accuracy or liveness guarantee is claimed. A photograph or screen replay may pass. Supervise scans, verify questionable records and keep manual registration available.

**Public portfolio deployment:** deploy the code with empty private directories, install the requirements and set FACETRACK_DEMO=1 in the hosting environment. Start a single Waitress process behind the platform's HTTPS proxy, for example:

```sh
FACETRACK_DEMO=1 waitress-serve --listen="0.0.0.0:${PORT:-8080}" --call app:create_app
```

Check for the **Synthetic demo** indicator before sharing. Only this mode is intended for public hosting. A browser camera on a hosted private app would transmit frames to that host. This project uses local processing in private mode and disables capture entirely in public demo mode.

## Verification

```sh
source .venv/bin/activate
python -m unittest discover -s tests -v
python -m flask --app app routes
```

The tests use isolated temporary storage. They cover login requirements, CSRF, validation, duplicate prevention, dashboard math, report contents, corrections, consent withdrawal, actual OpenCV LBPH training/matching on synthetic textures and demo isolation. A physical camera test requires an operator, a consenting participant and browser camera permission. To verify locally, enroll a participant, train, scan twice and check for one row. Then withdraw consent and confirm the scanner requires retraining.

## GitHub setup

This workspace already contains a Git repository. Review the files before the first commit:

```sh
git status --short
git add .
git diff --cached --stat
git commit -m "Build FaceTrack AI attendance workspace"
```

Create an empty GitHub repository, then connect it and push when ready. Replace YOUR-ACCOUNT with your GitHub username.

```sh
git remote add origin https://github.com/YOUR-ACCOUNT/facetrack-ai.git
git push -u origin HEAD
```

Private database files, session keys, face crops, trained models, .env and the virtual environment are excluded. Keep those exclusions when sharing the project.

## Future improvements

Add an explicit teaching calendar to count all-absent historical days, add a correction audit trail, and evaluate false-accept and false-reject rates with a consented validation set. A larger deployment would also need role-based permissions, login throttling and a storage retention policy.

## Native face detection preview

Run `python FaceTrackAI.py --face-preview` in the activated environment. Allow camera access for VS Code or Terminal in macOS settings. The local preview draws a green box around each detected face and prints the count. Press Q in the preview window to exit. This mode displays frames without saving images or recording attendance.

## Classes, late arrivals and roster import

From **Attendance → Add class**, enter a class or subject name and its start time in the server’s local timezone. Select the class in **Face scanner** or **Manual check-in**. Each student can attend multiple classes on one date. Arrival during the scheduled start minute or earlier is **On time**. A later minute is **Late**. Historical records and check-ins without a schedule use **General attendance** and **Unscheduled**. Dashboard totals count distinct students each day. History and report downloads can be filtered by class and arrival status.

From **Students → Import students**, download the CSV template or upload a UTF-8 CSV or XLSX workbook. Use the first worksheet with these column headers:

```csv
name,roll,department,semester,email
Example Student,FT001,Computer Science,2,student@example.invalid
```

Optional profile columns are program, section, academic_year, phone, birth_date, address, guardian_name and guardian_phone. Format roll numbers and phone numbers as text in Excel to keep leading zeros. Use up to 2,000 students per file within the app’s 2 MiB request limit. A duplicate roll or invalid row cancels the import. Imported students start with facial consent off.

The authenticated API accepts **POST /api/classes** with name and start_time, **POST /api/students/import** with multipart field file, and **POST /api/recognize?class_id=ID** with a JPEG. Available classes are included in **GET /api/dashboard**.
