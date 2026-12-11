"""Transactional ingestion, validation, fuzzy matching and human resolution."""
import csv
import hashlib
import io
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import date
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path

FIELDS = ('transaction_id', 'transaction_date', 'ifsc', 'currency', 'amount')
# Synthetic reference codes for demonstration, not a verified bank directory.
IFSC_CODES = ('DEMO0000001', 'DEMO0000002', 'TEST0000123', 'TEST0000456', 'MOCK0000789')
CURRENCIES = ('INR', 'USD', 'EUR', 'GBP', 'JPY', 'AUD', 'CAD', 'SGD', 'AED')
ALIASES = {'RUPEES': 'INR', 'RS': 'INR', 'US DOLLAR': 'USD', 'EURO': 'EUR'}

SCHEMA = '''
CREATE TABLE IF NOT EXISTS files (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, digest TEXT NOT NULL UNIQUE,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, row_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS records (
 id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id), row_number INTEGER NOT NULL,
 original TEXT NOT NULL, current TEXT NOT NULL, errors TEXT NOT NULL, original_errors TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('accepted','pending','resolved')), version INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, resolved_at TEXT,
 UNIQUE(file_id, row_number)
);
CREATE TABLE IF NOT EXISTS transactions (
 transaction_id TEXT PRIMARY KEY, transaction_date TEXT NOT NULL, ifsc TEXT NOT NULL,
 currency TEXT NOT NULL, amount TEXT NOT NULL, record_id INTEGER NOT NULL UNIQUE REFERENCES records(id)
);
CREATE TABLE IF NOT EXISTS audit (
 id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL REFERENCES records(id), action TEXT NOT NULL,
 actor TEXT NOT NULL, before_data TEXT NOT NULL, after_data TEXT NOT NULL, errors TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
'''


@contextmanager
def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize(path):
    with connect(path) as db:
        db.executescript(SCHEMA)
        db.execute('PRAGMA journal_mode=WAL')


def normalize(data):
    row = {field: str(data.get(field) or '').strip() for field in FIELDS}
    row['ifsc'] = row['ifsc'].upper()
    row['currency'] = row['currency'].upper()
    return row


def validate(db, row):
    errors = {}
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', row['transaction_id']):
        errors['transaction_id'] = 'Missing or invalid transaction ID'
    elif db.execute('SELECT 1 FROM transactions WHERE transaction_id=?', (row['transaction_id'],)).fetchone():
        errors['transaction_id'] = 'Duplicate transaction ID'
    try:
        if date.fromisoformat(row['transaction_date']).isoformat() != row['transaction_date']:
            raise ValueError()
    except ValueError:
        errors['transaction_date'] = 'Expected YYYY-MM-DD'
    if row['ifsc'] not in IFSC_CODES:
        errors['ifsc'] = 'IFSC not found in reference directory'
    if row['currency'] not in CURRENCIES:
        errors['currency'] = 'Unsupported currency code'
    try:
        amount = Decimal(row['amount'])
        if not amount.is_finite() or amount <= 0 or amount > Decimal('1000000000000') or not re.fullmatch(r'\d+(\.\d{1,2})?', row['amount']):
            raise InvalidOperation()
    except InvalidOperation:
        errors['amount'] = 'Expected positive amount with up to 2 decimal places'
    return errors


def suggestions(row, errors):
    """Return ranked explainable string matches; never automatically apply them."""
    out = {}
    for field, choices in [('ifsc', IFSC_CODES), ('currency', CURRENCIES)]:
        if field not in errors or not row[field]:
            continue
        value = row[field]
        scores = [(choice, SequenceMatcher(None, value, choice).ratio()) for choice in choices]
        if field == 'currency' and value in ALIASES:
            scores = [(choice, 1.0 if choice == ALIASES[value] else score) for choice, score in scores]
        scores.sort(key=lambda item: (-item[1], item[0]))
        out[field] = [{'value': choice, 'score': round(score * 100)} for choice, score in scores[:3] if score >= .5]
    return out


def insert_transaction(db, row, record_id):
    values = [row[f] for f in FIELDS]
    values[-1] = str(Decimal(values[-1]).quantize(Decimal('0.01')))
    db.execute('INSERT INTO transactions VALUES (?,?,?,?,?,?)', (*values, record_id))


def ingest(path, name, content):
    if len(content) > 5 * 1024 * 1024:
        raise ValueError('CSV exceeds 5 MB')
    digest = hashlib.sha256(content).hexdigest()
    try:
        reader = csv.DictReader(io.StringIO(content.decode('utf-8-sig'), newline=''), strict=True)
        if not reader.fieldnames or len(reader.fieldnames) != len(FIELDS) or set(reader.fieldnames) != set(FIELDS):
            raise ValueError('CSV header must contain exactly: ' + ', '.join(FIELDS))
        rows = list(reader)
    except (UnicodeError, csv.Error) as exc:
        raise ValueError('Invalid UTF-8 CSV') from exc
    if len(rows) > 20000:
        raise ValueError('CSV exceeds 20,000 rows')
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        prior = db.execute('SELECT id FROM files WHERE digest=?', (digest,)).fetchone()
        if prior:
            return {'file_id': prior['id'], 'duplicate': True}
        file_id = db.execute('INSERT INTO files(name,digest,row_count) VALUES(?,?,?)', (Path(name).name[:200], digest, len(rows))).lastrowid
        accepted = pending = 0
        for number, raw in enumerate(rows, start=2):
            row = normalize(raw)
            errors = validate(db, row)
            if None in raw or any(raw.get(f) is None for f in FIELDS):
                errors['_row'] = 'CSV column count mismatch; review full record'
            original = {str(k) if k is not None else '_extra_columns': v for k, v in raw.items()}
            status = 'pending' if errors else 'accepted'
            rid = db.execute('INSERT INTO records(file_id,row_number,original,current,errors,original_errors,status) VALUES(?,?,?,?,?,?,?)',
                             (file_id,number,json.dumps(original),json.dumps(row),json.dumps(errors),json.dumps(errors),status)).lastrowid
            if errors:
                pending += 1
            else:
                insert_transaction(db, row, rid)
                accepted += 1
        return {'file_id': file_id, 'accepted': accepted, 'pending': pending, 'duplicate': False}


def resolve(path, record_id, data, version, actor='demo-reviewer'):
    if not isinstance(data, dict) or set(data) != set(FIELDS):
        raise ValueError('All five record fields must be supplied')
    row = normalize(data)
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        record = db.execute('SELECT * FROM records WHERE id=?', (record_id,)).fetchone()
        if not record:
            raise LookupError('Record not found')
        if record['status'] != 'pending' or record['version'] != version:
            raise RuntimeError('Record changed; reload before reviewing')
        errors = validate(db, row)
        status = 'pending' if errors else 'resolved'
        db.execute('UPDATE records SET current=?,errors=?,status=?,version=version+1,resolved_at=CASE WHEN ?=\'resolved\' THEN CURRENT_TIMESTAMP ELSE NULL END WHERE id=?',
                   (json.dumps(row),json.dumps(errors),status,status,record_id))
        db.execute('INSERT INTO audit(record_id,action,actor,before_data,after_data,errors) VALUES(?,?,?,?,?,?)',
                   (record_id,'resubmit_failed' if errors else 'resolved',actor,record['current'],json.dumps(row),json.dumps(errors)))
        if not errors:
            insert_transaction(db, row, record_id)
        return {'status': status, 'errors': errors, 'version': version+1}


def records(path, status='pending'):
    with connect(path) as db:
        result = []
        query = 'SELECT r.*,f.name AS file_name FROM records r JOIN files f ON r.file_id=f.id'
        args = ()
        if status != 'all':
            query += ' WHERE r.status=?'
            args = (status,)
        for raw in db.execute(query+' ORDER BY r.id DESC LIMIT 500', args):
            row = dict(raw)
            for key in ('original','current','errors','original_errors'):
                row[key] = json.loads(row[key])
            row['suggestions'] = suggestions(row['current'],row['errors'])
            result.append(row)
        return result


def analytics(path):
    with connect(path) as db:
        counts = dict.fromkeys(('accepted','pending','resolved'),0)
        for r in db.execute('SELECT status,COUNT(*) n FROM records GROUP BY status'):
            counts[r['status']] = r['n']
        causes = {}
        for r in db.execute('SELECT original_errors FROM records'):
            for field in json.loads(r['original_errors']):
                causes[field] = causes.get(field,0)+1
        files = [dict(r) for r in db.execute('''SELECT f.name,f.row_count, f.created_at,
            SUM(CASE WHEN r.status IN ('pending','resolved') THEN 1 ELSE 0 END) anomalies,
            SUM(CASE WHEN r.status='pending' THEN 1 ELSE 0 END) pending
            FROM files f LEFT JOIN records r ON f.id=r.file_id GROUP BY f.id ORDER BY anomalies DESC,f.id DESC''')]
        trend = [dict(r) for r in db.execute('''SELECT date(f.created_at) day,COUNT(r.id) total,
            SUM(CASE WHEN r.status IN ('pending','resolved') THEN 1 ELSE 0 END) anomalies
            FROM files f LEFT JOIN records r ON f.id=r.file_id GROUP BY day ORDER BY day''')]
        return {'counts':counts,'total':sum(counts.values()),'causes':causes,'files':files,'trend':trend}


def audit_log(path, record_id):
    with connect(path) as db:
        return [dict(r) for r in db.execute('SELECT * FROM audit WHERE record_id=? ORDER BY id DESC',(record_id,))]
