# RotQR Classroom / PLICKERS 2.0

This project is based on the supplied `PLICKERS-2.O` project and incorporates the QR-card/scanner approach from `AKSSY(2).zip`. Existing question, test, response, and reporting services are retained for teachers.

## Role permissions

### System administrator
- Administrator dashboard and overview.
- Create and manage teacher accounts; reset temporary passwords and activate/deactivate accounts.
- Create, edit, archive, and manage classes.
- Assign teachers to classes.
- Add, edit, remove, and import student rosters.
- Generate and download QR-card PDFs for all classes.
- View completed test results and download reports across classes.
- No Question Management, Test Management, or Scanner access.

### Teacher
- Teacher dashboard.
- View only assigned classes and their student rosters.
- Create/import questions and manage tests for assigned classes.
- Use the classroom scanner with Start Scanner and Stop Scanner controls.
- View results and download reports only for assigned classes.
- No teacher-account management, class creation/assignment, master-roster editing/import, or QR-card PDF download.

Role restrictions are enforced on the server, not only by hiding navigation links.

## QR card PDF design

- A4 landscape, two student cards side by side per page.
- Full QR image is printed at **15.5 cm × 15.5 cm**, including the white quiet zone. The black QR symbol itself is smaller because the quiet zone is part of the image.
- Version 1 QR, error correction M, four-module quiet zone, and a short eight-character random QR token. This keeps the QR pattern at the lowest practical density while retaining a useful error-correction level.
- Payload format: `ROTQR:<8-character-token>`. Student name and student ID are printed below the QR and are not embedded in the payload.
- Red circular orientation marker above each QR; thin centre divider; white background.
- Two cards per A4 landscape page; the white quiet-zone area can visually cross the centre divider, matching the supplied reference.
- Reprinting a card uses the same stored QR token. Legacy `student_token` values remain accepted for cards printed by older versions.

Print at **Actual Size / 100%**. Disable “Fit to page” if the PDF reader offers that option.

## Scanner implementation

- ZXing-C++ (`zxing-cpp`, imported as `zxingcpp`) is the preferred multi-QR decoder. OpenCV decoding is retained as a fallback/supplement.
- Multiple QR codes are decoded from one frame; overlapping image regions are used as recovery when OpenCV returns only part of a group.
- Red circular markers are detected separately and paired one-to-one with QR quadrilaterals.
- Orientation follows the supplied GitHub angle decoder: **TOP=A, RIGHT=B, BOTTOM=C, LEFT=D**.
- A response is processed only when its QR identity and marker orientation are both detected. Duplicate responses remain protected by the existing response-processing/database logic.
- Browser camera access requires HTTPS or localhost. Start/Stop controls manage the browser camera stream; stopping does not delete accepted responses. Scanning automatically ends when the active class has received all expected responses. A teacher can stop manually when a student is absent.

## Local setup (Windows / PowerShell)

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`. Camera access from another device requires HTTPS and a reachable host address.

## First administrator login

On a fresh database, the initial administrator is created with:

- Username: `admin`
- Temporary password: `Admin@12345`

The administrator must change this password on first login. Before using real student data or deploying publicly, set `INITIAL_ADMIN_USERNAME`, `INITIAL_ADMIN_PASSWORD`, and a unique `SECRET_KEY` in the environment. Passwords are stored as hashes. Teacher accounts are created by the administrator; there is no public teacher sign-up.

## Database persistence

The default SQLite database is `rotqr.db` in the project directory. On hosting platforms with ephemeral filesystems, attach persistent storage and set `DATABASE_PATH` to a file path on that disk, for example `DATABASE_PATH=/var/data/rotqr.db`. Keep regular backups.

## Verification

The package includes tests for QR generation/PDF layout, response processing, question import, marker detection, QR detection, and the four orientation directions. The four-card synthetic scanner test exercises simultaneous QR decoding and marker matching.

Run after installing requirements:

```powershell
python -m pytest tests -q
```

The current build was syntax-checked and its QR, orientation, marker, QR-detection, response-processing, and question-import tests were run in the build environment. Browser camera permission and physical-camera performance still require a real device test with the printed cards.
