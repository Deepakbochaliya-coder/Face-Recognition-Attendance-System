import csv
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
