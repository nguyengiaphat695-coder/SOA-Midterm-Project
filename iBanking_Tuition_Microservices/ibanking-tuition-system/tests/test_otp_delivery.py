"""Fault-boundary tests of the real OTP function with explicit simulated DB/SMTP I/O.
These tests do not claim to replace PostgreSQL/process-restart integration tests.
"""
from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4, UUID
from unittest.mock import Mock

import psycopg2
import pytest
from fastapi import HTTPException
from conftest import load_service


class ProcessStopped(BaseException):
    pass


@pytest.fixture
def delivery(monkeypatch):
    p = load_service('payment-service')
    tx = {'id': str(uuid4()), 'payer_id': str(uuid4()), 'account_id': str(uuid4()),
          'student_name': 'Sinh viên demo', 'student_code': '523H0120',
          'tuition_fee_id': str(uuid4()), 'status': 'PENDING_CONFIRM', 'amount': 11500000,
          'expires_at': p.now()+timedelta(minutes=8), 'otp_expires_at': None,
          'otp_sent_at': None, 'release_pending': True, 'notification_sent_at': None}
    stored, emails = {}, []
    acknowledge = {'fail': False}
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, statement, params=()):
            if 'INSERT INTO otps' in statement:
                stored.update(hmac=params[1], fingerprint=params[2], deadline=params[3])
            elif "SET status='OTP_SENT'" in statement:
                tx.update(status='OTP_SENT', otp_expires_at=params[0], otp_sent_at=None)
            elif 'SET otp_sent_at=now()' in statement:
                if acknowledge['fail']:
                    raise psycopg2.OperationalError('interruption before saving SMTP acknowledgement')
                tx['otp_sent_at'] = p.now()
        def fetchone(self): return None
    class Connection:
        def cursor(self): return Cursor()
    @contextmanager
    def db(): yield Connection()
    @contextmanager
    def lock(*args, **kwargs): yield True
    monkeypatch.setattr(p, 'db', db)
    monkeypatch.setattr(p, 'transaction_lock', lock)
    monkeypatch.setattr(p, 'load_tx', lambda *args: tx.copy())
    monkeypatch.setattr(p, 'upstream', lambda method, base, path, **kwargs:
        {'reservedBy': tx['id'], 'status': 'PENDING_PAYMENT'} if '/tuitions/' in path
        else {'balance': 15000000, 'email': 'payer@example.test'})
    monkeypatch.setattr(p.secrets, 'randbelow', Mock(side_effect=[111111, 222222, 333333]))
    def send(*args): emails.append(args)
    monkeypatch.setattr(p, 'send_email', send)
    return p, tx, stored, emails, acknowledge, send


def confirm(p, tx):
    return p.confirm_payment(UUID(tx['id']), p.ConfirmBody(acceptTerms=True), {'sub': tx['payer_id']})


def test_crash_after_otp_commit_is_recovered_with_a_fresh_code(delivery, monkeypatch):
    p, tx, stored, emails, _, send = delivery
    def stopped(*args): raise ProcessStopped()
    monkeypatch.setattr(p, 'send_email', stopped)
    with pytest.raises(ProcessStopped): confirm(p, tx)
    assert tx['status'] == 'OTP_SENT' and tx['otp_sent_at'] is None and not emails
    old_hash, old_deadline = stored['hmac'], stored['deadline']
    monkeypatch.setattr(p, 'send_email', send)
    p.recover_one(tx['id'])
    assert tx['otp_sent_at'] and len(emails) == 1
    assert stored['hmac'] != old_hash
    assert stored['hmac'] == p.otp_hash(tx['id'], '222222')
    assert stored['deadline'] == old_deadline
    assert stored['deadline'] <= tx['expires_at']


def test_lost_delivery_ack_invalidates_old_code_without_extending_expiry(delivery):
    p, tx, stored, emails, acknowledgement, _ = delivery
    acknowledgement['fail'] = True
    with pytest.raises(psycopg2.OperationalError): confirm(p, tx)
    first_hash, first_deadline = stored['hmac'], stored['deadline']
    assert len(emails) == 1 and tx['otp_sent_at'] is None
    acknowledgement['fail'] = False
    p.recover_one(tx['id'])
    assert tx['otp_sent_at'] and len(emails) == 2
    assert first_hash != stored['hmac'] and first_deadline == stored['deadline']
    assert emails[0][3] != emails[1][3]  # Distinct issuance Message-IDs.


def test_failed_smtp_stays_recoverable_and_does_not_pay(delivery, monkeypatch):
    p, tx, stored, emails, _, send = delivery
    monkeypatch.setattr(p, 'send_email', Mock(side_effect=OSError('SMTP offline')))
    with pytest.raises(HTTPException) as err: confirm(p, tx)
    assert err.value.status_code == 503
    assert tx['status'] == 'OTP_SENT' and tx['otp_sent_at'] is None
    assert not emails
    with pytest.raises(HTTPException) as err:
        p.verify_otp(UUID(tx['id']), p.OTPBody(otp='111111'), {'sub': tx['payer_id']})
    assert err.value.status_code == 503
    monkeypatch.setattr(p, 'send_email', send)
    p.recover_one(tx['id'])
    assert tx['status'] == 'OTP_SENT' and tx['otp_sent_at']


def test_confirm_replay_after_delivered_does_not_issue_another_code(delivery):
    p, tx, stored, emails, _, _ = delivery
    first = confirm(p, tx)
    old_hash = stored['hmac']
    second = confirm(p, tx)
    assert first == second
    assert len(emails) == 1 and stored['hmac'] == old_hash
