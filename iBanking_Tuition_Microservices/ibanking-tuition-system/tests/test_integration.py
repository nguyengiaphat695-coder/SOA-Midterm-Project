"""Real PostgreSQL + actual FastAPI endpoints; SMTP outbox is captured in memory.

Creates and drops ONLY unique ibk_test_* databases. Never changes application demo DBs.
Run with TEST_DATABASE_URL pointing to an expendable PostgreSQL admin connection,
or: docker compose --profile test run --build --rm test-runner
"""
import concurrent.futures
import time
import threading
import jwt
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4, UUID

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import make_dsn, parse_dsn
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
import os
import re

from conftest import ROOT, load_service

pytestmark = pytest.mark.skipif(not (os.getenv('TEST_DATABASE_URL') or os.getenv('TEST_DB_HOST')), reason='Requires real PostgreSQL: TEST_DATABASE_URL or TEST_DB_HOST not set')
FEE_A = 'c0eebc99-9c0b-4ef8-bb6d-6bb9bd380c33'
FEE_B = 'd0eebc99-9c0b-4ef8-bb6d-6bb9bd380d44'
FEE_C = 'e2eebc99-9c0b-4ef8-bb6d-6bb9bd380e88'


@pytest.fixture
def env():
    base = os.getenv('TEST_DATABASE_URL') or make_dsn(
        host=os.environ['TEST_DB_HOST'], port=os.getenv('TEST_DB_PORT', '5432'),
        user=os.getenv('TEST_DB_USER', 'postgres'), password=os.environ['TEST_DB_PASSWORD'], dbname='postgres')
    admin = psycopg2.connect(base)
    admin.autocommit = True
    names, urls, modules, clients, outbox = {}, {}, {}, {}, {}
    secret = 'test_only_32_char_shared_jwt_secret_2026'
    def query(service, statement, params=()):
        with psycopg2.connect(urls[service]) as conn, conn.cursor() as cur:
            cur.execute(statement, params)
            return cur.fetchall() if cur.description else []
    try:
        for service, script in [('user','02-user-db.sql'),('tuition','03-tuition-db.sql'),('payment','04-payment-db.sql')]:
            name = 'ibk_test_' + service + '_' + uuid4().hex[:12]
            with admin.cursor() as cur:
                cur.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
            names[service] = name
            dsn = parse_dsn(base)
            dsn['dbname'] = name
            urls[service] = make_dsn(**dsn)
            query(service, (ROOT/'database/init'/script).read_text(encoding='utf-8'))
            module = load_service(service+'-service')
            module.DB_URL, module.JWT_SECRET, module.INTERNAL_TOKEN = urls[service], secret, secret
            modules[service] = module
            clients[service] = TestClient(module.app)
        payment = modules['payment']
        payment.OTP_SECRET = secret
        def upstream(method, base_url, path, **kwargs):
            service = 'user' if base_url == payment.USER_URL else 'tuition'
            response = clients[service].request(method, path, headers={'X-Service-Token':secret}, **kwargs)
            if response.status_code >= 400:
                raise HTTPException(503 if response.status_code >= 500 else response.status_code, response.json()['detail'])
            return response.json()
        payment.upstream = upstream
        payment.send_email = lambda to, subject, body, message_id: outbox.update({message_id:(to,subject,body)})
        def login(name='nguyenvana'):
            response = clients['user'].post('/api/v1/auth/login', json={'username':name,'password':'123456'})
            assert response.status_code == 200, response.text
            return {'Authorization':'Bearer '+response.json()['accessToken']}
        def create(auth, fee=FEE_A, key=None):
            return clients['payment'].post('/api/v1/payments', headers={**auth,'Idempotency-Key':key or str(uuid4())}, json={'tuitionFeeId':fee})
        def otp(auth, tx_id):
            response = clients['payment'].post(f'/api/v1/payments/{tx_id}/confirm', headers=auth, json={'acceptTerms':True})
            assert response.status_code == 200, response.text
            assert response.json()['otpSentAt'] is not None
            newest = next(v for k,v in reversed(list(outbox.items())) if k.startswith('otp-'+tx_id+'-'))
            return re.search(r': ([0-9]{6})\n', newest[2]).group(1)
        def verify(auth, tx_id, code):
            return clients['payment'].post(f'/api/v1/payments/{tx_id}/verify-otp',headers=auth,json={'otp':code})
        yield SimpleNamespace(payment=payment, modules=modules, clients=clients, query=query, login=login,
                              create=create, otp=otp, verify=verify, upstream=upstream, outbox=outbox, urls=urls, secret=secret)
    finally:
        for client in clients.values():
            client.close()
        for name in names.values():
            assert name.startswith('ibk_test_')
            with admin.cursor() as cur:
                cur.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
        admin.close()


def test_full_payment_and_replay(env):
    auth = env.login()
    key = str(uuid4())
    tx = env.create(auth, key=key).json()
    tx_id = tx['transactionId']
    code = env.otp(auth,tx_id)
    response = env.verify(auth,tx_id,code)
    assert response.status_code == 200 and response.json()['status'] == 'SUCCESS'
    assert env.verify(auth,tx_id,'000000').json()['status'] == 'SUCCESS'
    assert env.create(auth,key=key).json()['transactionId'] == tx_id
    assert env.query('user','SELECT balance FROM accounts WHERE account_number=%s',('1020304050',))[0][0] == 3500000
    assert env.query('user','SELECT count(*) FROM account_debits WHERE transaction_id=%s',(tx_id,))[0][0] == 1
    assert env.query('tuition','SELECT status FROM tuition_fees WHERE id=%s',(FEE_A,))[0][0] == 'PAID'
    status,completed,pending = env.query('payment','SELECT status,completed_at,release_pending FROM transactions WHERE id=%s',(tx_id,))[0]
    assert status == 'SUCCESS' and completed and not pending
    assert 'receipt-'+tx_id in env.outbox


def test_exact_balance_can_pay(env):
    env.query('user',"UPDATE accounts SET balance=11500000 WHERE account_number='1020304050'")
    auth = env.login()
    tx_id = env.create(auth).json()['transactionId']
    assert env.verify(auth,tx_id,env.otp(auth,tx_id)).json()['status'] == 'SUCCESS'
    assert env.query('user',"SELECT balance FROM accounts WHERE account_number='1020304050'")[0][0] == 0


def test_missing_student_paid_fee_and_insufficient_funds(env):
    auth = env.login('phaminhc')
    assert env.clients['tuition'].get('/api/v1/tuitions/NO_SUCH_STUDENT',headers=auth).status_code == 404
    assert env.create(auth).status_code == 422
    paid = env.query('tuition',"SELECT id FROM tuition_fees WHERE status='PAID'")[0][0]
    assert env.create(auth,str(paid)).status_code == 409


def test_ownership_and_client_amount_rejected(env):
    auth = env.login()
    other = env.login('tranthib')
    tx_id = env.create(auth).json()['transactionId']
    assert env.clients['payment'].get('/api/v1/payments/'+tx_id,headers=other).status_code == 403
    assert env.clients['payment'].post('/api/v1/payments/'+tx_id+'/confirm',headers=other,json={'acceptTerms':True}).status_code == 403
    assert env.clients['payment'].post('/api/v1/payments',headers={**auth,'Idempotency-Key':str(uuid4())},json={'tuitionFeeId':FEE_A,'amount':1}).status_code == 422
    assert env.clients['user'].post('/api/v1/auth/login',json={'username':'nguyenvana','password':'wrong'}).status_code == 401
    assert env.clients['user'].get('/api/v1/users/me').status_code == 401


def test_wrong_otp_limit_releases_fee(env):
    auth = env.login()
    tx_id = env.create(auth).json()['transactionId']
    code = env.otp(auth,tx_id)
    wrong = '000000' if code != '000000' else '111111'
    for attempt in range(5):
        assert env.verify(auth,tx_id,wrong).status_code == (429 if attempt == 4 else 422)
    assert env.query('payment','SELECT status FROM transactions WHERE id=%s',(tx_id,))[0][0] == 'FAILED'
    assert env.query('tuition','SELECT status FROM tuition_fees WHERE id=%s',(FEE_A,))[0][0] == 'UNPAID'
    assert env.query('user','SELECT count(*) FROM account_debits')[0][0] == 0


def test_otp_for_another_transaction_fails(env):
    auth = env.login()
    a = env.create(auth).json()['transactionId']
    b = env.create(auth,FEE_B).json()['transactionId']
    a_code, b_code = env.otp(auth,a), env.otp(auth,b)
    assert a_code != b_code
    assert env.verify(auth,b,a_code).status_code == 422


def test_worker_expires_abandoned_otp(env):
    auth = env.login()
    tx_id = env.create(auth).json()['transactionId']
    env.otp(auth,tx_id)
    env.query('payment',"UPDATE transactions SET otp_expires_at=now()-interval '1 second' WHERE id=%s",(tx_id,))
    env.payment.reconcile_once()
    row = env.query('payment','SELECT status,completed_at,release_pending FROM transactions WHERE id=%s',(tx_id,))[0]
    assert row[0] == 'EXPIRED' and row[1] and not row[2]
    assert env.query('tuition','SELECT status FROM tuition_fees WHERE id=%s',(FEE_A,))[0][0] == 'UNPAID'


def test_otp_expiry_never_exceeds_reservation(env):
    auth = env.login()
    tx_id = env.create(auth).json()['transactionId']
    env.query('payment',"UPDATE transactions SET expires_at=now()+interval '20 seconds' WHERE id=%s",(tx_id,))
    code = env.otp(auth,tx_id)
    row = env.query('payment','SELECT expires_at,otp_expires_at FROM transactions WHERE id=%s',(tx_id,))[0]
    assert row[1] <= row[0]
    assert len(code) == 6


def test_lost_debit_acknowledgement_recovers_once(env):
    auth = env.login()
    tx_id = env.create(auth).json()['transactionId']
    code = env.otp(auth,tx_id)
    def uncertain(method,base,path,**kwargs):
        result = env.upstream(method,base,path,**kwargs)
        if path.endswith('/debit'):
            raise HTTPException(503,'Acknowledgement lost after commit')
        return result
    env.payment.upstream = uncertain
    assert env.verify(auth,tx_id,code).json()['status'] == 'PROCESSING'
    env.payment.upstream = env.upstream
    env.payment.recover_one(tx_id)
    assert env.query('payment','SELECT status FROM transactions WHERE id=%s',(tx_id,))[0][0] == 'SUCCESS'
    assert env.query('user','SELECT count(*) FROM account_debits WHERE transaction_id=%s',(tx_id,))[0][0] == 1


def test_failed_release_is_retried_by_worker(env):
    auth = env.login()
    tx_id = env.create(auth).json()['transactionId']
    code = env.otp(auth,tx_id)
    env.query('user',"UPDATE accounts SET balance=0 WHERE account_number='1020304050'")
    def broken_release(method,base,path,**kwargs):
        if path.endswith('/release'):
            raise HTTPException(503,'Tuition temporarily offline')
        return env.upstream(method,base,path,**kwargs)
    env.payment.upstream = broken_release
    assert env.verify(auth,tx_id,code).status_code == 422
    assert env.query('payment','SELECT status,release_pending FROM transactions WHERE id=%s',(tx_id,))[0] == ('FAILED',True)
    assert env.query('tuition','SELECT status FROM tuition_fees WHERE id=%s',(FEE_A,))[0][0] == 'PROCESSING'
    env.payment.upstream = env.upstream
    env.payment.reconcile_once()
    assert env.query('tuition','SELECT status FROM tuition_fees WHERE id=%s',(FEE_A,))[0][0] == 'UNPAID'
    assert env.query('payment','SELECT release_pending FROM transactions WHERE id=%s',(tx_id,))[0][0] is False


def test_recover_interrupted_initial_reservation(env):
    auth = env.login()
    def outage(*args,**kwargs):
        if args[2].endswith('/reserve'):
            raise HTTPException(503,'Down during initiation')
        return env.upstream(*args,**kwargs)
    env.payment.upstream = outage
    assert env.create(auth).status_code == 503
    tx_id = str(env.query('payment','SELECT id FROM transactions')[0][0])
    env.payment.upstream = env.upstream
    env.payment.reconcile_once()
    assert env.query('payment','SELECT status FROM transactions WHERE id=%s',(tx_id,))[0][0] == 'PENDING_CONFIRM'


def wait_for_database_lock_waiters(env, service, table, expected=2):
    deadline = time.monotonic()+3
    while time.monotonic()<deadline:
        count = env.query(service, """SELECT count(*) FROM pg_stat_activity
          WHERE datname=current_database() AND wait_event_type='Lock'
          AND query LIKE %s""", ('%FROM '+table+'%FOR UPDATE%',))[0][0]
        if count >= expected:
            return count
        time.sleep(.02)
    raise AssertionError(f'{expected} requests did not overlap while waiting for the {table} row lock')


def assert_financial_state(env, starting_balances):
    payments = env.query('payment', 'SELECT id,payer_id,account_id,tuition_fee_id,amount,status FROM transactions')
    ledger = {str(r[0]): r for r in env.query('user', 'SELECT transaction_id,payer_id,account_id,amount FROM account_debits')}
    fees = {str(r[0]): r for r in env.query('tuition', 'SELECT id,status,paid_by_transaction_id FROM tuition_fees')}
    for tx_id, payer_id, account_id, fee_id, amount, status in payments:
        if status == 'SUCCESS':
            debit = ledger[str(tx_id)]
            assert (str(debit[1]),str(debit[2]),debit[3]) == (str(payer_id),str(account_id),amount)
            assert fees[str(fee_id)][1] == 'PAID'
            assert str(fees[str(fee_id)][2]) == str(tx_id)
        elif status in ('FAILED','EXPIRED'):
            assert str(tx_id) not in ledger
    assert len(ledger) == sum(row[-1]=='SUCCESS' for row in payments)
    for number, initial in starting_balances.items():
        account_id, balance = env.query('user', 'SELECT id,balance FROM accounts WHERE account_number=%s',(number,))[0]
        spent = sum(r[3] for r in ledger.values() if str(r[2]) == str(account_id))
        assert balance == initial-spent and balance >= 0


def test_same_account_concurrent_spend(env):
    auth = env.login()
    a,b = [env.create(auth,fee).json()['transactionId'] for fee in (FEE_A,FEE_B)]
    ca,cb = env.otp(auth,a),env.otp(auth,b)
    gate = threading.Barrier(2)
    def verify(tx_id,code):
        gate.wait(timeout=5)
        return env.verify(auth,tx_id,code)
    # Hold the real account row until BOTH requests are observed blocked inside PostgreSQL.
    blocker = psycopg2.connect(env.urls['user'])
    try:
        with blocker.cursor() as cur:
            cur.execute("SELECT id FROM accounts WHERE account_number='1020304050' FOR UPDATE")
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(verify,a,ca),pool.submit(verify,b,cb)]
            try:
                assert wait_for_database_lock_waiters(env,'user','accounts') >= 2
            finally:
                blocker.commit()
            responses = [f.result(timeout=10) for f in futures]
    finally:
        blocker.close()
    assert sorted(r.status_code for r in responses) == [200,422]
    assert env.query('payment','SELECT status FROM transactions ORDER BY status') == [('FAILED',),('SUCCESS',)]
    assert_financial_state(env, {'1020304050':15000000})
    winner = env.query('payment', "SELECT id,tuition_fee_id,amount FROM transactions WHERE status='SUCCESS'")[0]
    assert env.query('user', "SELECT balance FROM accounts WHERE account_number='1020304050'")[0][0] == 15000000-winner[2]
    loser_fee = FEE_B if str(winner[1]) == FEE_A else FEE_A
    assert env.query('tuition','SELECT status FROM tuition_fees WHERE id=%s',(loser_fee,))[0][0] == 'UNPAID'
    history = env.clients['payment'].get('/api/v1/users/me/transactions',headers=auth).json()
    assert {r['transactionId'] for r in history['items']} == {a,b}


def test_two_accounts_concurrently_pay_one_fee(env):
    auths = [env.login('tranthib'),env.login('doquangd')]
    gate = threading.Barrier(2)
    def create(auth):
        gate.wait(timeout=5)
        return env.create(auth,FEE_C)
    blocker = psycopg2.connect(env.urls['tuition'])
    try:
        with blocker.cursor() as cur:
            cur.execute('SELECT id FROM tuition_fees WHERE id=%s FOR UPDATE',(FEE_C,))
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(create,auth) for auth in auths]
            try:
                assert wait_for_database_lock_waiters(env,'tuition','tuition_fees') >= 2
            finally:
                blocker.commit()
            responses = [f.result(timeout=10) for f in futures]
    finally:
        blocker.close()
    assert sorted(r.status_code for r in responses) == [201,409]
    winner = next(i for i,r in enumerate(responses) if r.status_code==201)
    tx_id = responses[winner].json()['transactionId']
    assert env.verify(auths[winner],tx_id,env.otp(auths[winner],tx_id)).json()['status'] == 'SUCCESS'
    env.payment.reconcile_once()
    assert_financial_state(env, {'1020304051':20000000,'1020304053':20000000})
    balances = [env.clients['user'].get('/api/v1/users/me',headers=auth).json()['balance'] for auth in auths]
    assert balances[winner] == 11300000 and balances[1-winner] == 20000000
    assert env.query('payment', "SELECT count(*) FROM transactions WHERE status='SUCCESS'")[0][0] == 1
    assert env.query('payment', "SELECT count(*) FROM transactions WHERE status='FAILED' AND release_pending")[0][0] == 0


def test_same_transaction_parallel_verification(env):
    auth = env.login()
    tx_id = env.create(auth).json()['transactionId']
    code = env.otp(auth,tx_id)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: env.verify(auth,tx_id,code),range(2)))
    assert all(r.status_code==200 and r.json()['status']=='SUCCESS' for r in results)
    assert env.query('user','SELECT count(*) FROM account_debits WHERE transaction_id=%s',(tx_id,))[0][0] == 1
    assert env.query('payment','SELECT used FROM otps WHERE transaction_id=%s',(tx_id,))[0][0] is True


def test_confirm_requires_terms_and_rechecks_changed_balance(env):
    auth=env.login()
    tx_id=env.create(auth).json()['transactionId']
    assert env.clients['payment'].post(f'/api/v1/payments/{tx_id}/confirm',headers=auth,json={'acceptTerms':False}).status_code == 422
    assert not env.outbox
    env.query('user',"UPDATE accounts SET balance=0 WHERE account_number='1020304050'")
    assert env.clients['payment'].post(f'/api/v1/payments/{tx_id}/confirm',headers=auth,json={'acceptTerms':True}).status_code == 422
    assert env.query('tuition','SELECT status FROM tuition_fees WHERE id=%s',(FEE_A,))[0][0] == 'UNPAID'
    assert env.query('user','SELECT count(*) FROM account_debits')[0][0] == 0


def test_other_user_cannot_verify_even_with_the_correct_otp(env):
    auth=env.login(); other=env.login('tranthib')
    tx_id=env.create(auth).json()['transactionId']; code=env.otp(auth,tx_id)
    assert env.verify(other,tx_id,code).status_code == 403
    assert env.query('user','SELECT count(*) FROM account_debits')[0][0] == 0
    assert env.query('payment','SELECT used FROM otps WHERE transaction_id=%s',(tx_id,))[0][0] is False


def test_idempotency_key_replay_parallel_and_different_payload(env):
    auth=env.login(); key=str(uuid4()); gate=threading.Barrier(2)
    def create(_):
        gate.wait(timeout=5)
        return env.create(auth,key=key)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(create,range(2)))
    assert sorted(r.status_code for r in responses) == [200,201]
    ids={r.json()['transactionId'] for r in responses}
    assert len(ids) == 1 and env.query('payment','SELECT count(*) FROM transactions')[0][0] == 1
    assert env.create(auth,FEE_B,key=key).status_code == 409


def test_otp_collision_is_retried_and_deadline_and_hmac_are_correct(env,monkeypatch):
    auth=env.login()
    a=env.create(auth).json()['transactionId']; b=env.create(auth,FEE_B).json()['transactionId']
    values=iter([123456,123456,654321])
    monkeypatch.setattr(env.payment.secrets,'randbelow',lambda _:next(values))
    a_code=env.otp(auth,a); b_code=env.otp(auth,b)
    assert a_code == '123456' and b_code == '654321'
    row=env.query('payment','SELECT code_hmac,code_fingerprint,expires_at FROM otps WHERE transaction_id=%s',(a,))[0]
    assert row[0] == env.payment.otp_hash(a,a_code) and row[0] != a_code
    assert row[2] <= env.payment.now()+timedelta(minutes=5)


def test_smtp_failure_recovers_after_payment_lifespan_starts(env):
    auth=env.login(); tx_id=env.create(auth).json()['transactionId']
    original=env.payment.send_email
    def broken(*args): raise OSError('SMTP offline')
    env.payment.send_email=broken
    response=env.clients['payment'].post(f'/api/v1/payments/{tx_id}/confirm',headers=auth,json={'acceptTerms':True})
    assert response.status_code == 503
    assert env.query('payment','SELECT status,otp_sent_at FROM transactions WHERE id=%s',(tx_id,))[0] == ('OTP_SENT',None)
    old_hash,old_deadline=env.query('payment','SELECT code_hmac,expires_at FROM otps WHERE transaction_id=%s',(tx_id,))[0]
    env.payment.send_email=original
    # TestClient context actually starts/stops the recovery worker. Services/SMTP are still simulated.
    env.query('payment',"UPDATE transactions SET retry_after=now()-interval '1 second' WHERE id=%s",(tx_id,))
    with TestClient(env.payment.app):
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            if env.query('payment','SELECT otp_sent_at FROM transactions WHERE id=%s',(tx_id,))[0][0]:break
            time.sleep(.05)
        else:raise AssertionError('The startup worker did not retry OTP delivery')
    new_hash,new_deadline=env.query('payment','SELECT code_hmac,expires_at FROM otps WHERE transaction_id=%s',(tx_id,))[0]
    assert new_hash != old_hash and new_deadline == old_deadline
    assert env.query('user','SELECT count(*) FROM account_debits')[0][0] == 0


def test_receipt_failure_does_not_reverse_payment_and_worker_retries(env):
    auth=env.login();tx_id=env.create(auth).json()['transactionId'];code=env.otp(auth,tx_id)
    original=env.payment.send_email
    def broken_receipt(to,subject,body,message_id):
        if message_id.startswith('receipt-'):raise OSError('SMTP unavailable for receipt')
        return original(to,subject,body,message_id)
    env.payment.send_email=broken_receipt
    assert env.verify(auth,tx_id,code).json()['status'] == 'SUCCESS'
    assert env.query('payment','SELECT notification_sent_at FROM transactions WHERE id=%s',(tx_id,))[0][0] is None
    assert_financial_state(env,{'1020304050':15000000})
    env.payment.send_email=original
    env.payment.recover_one(tx_id)
    assert env.query('payment','SELECT notification_sent_at FROM transactions WHERE id=%s',(tx_id,))[0][0]
    assert 'receipt-'+tx_id in env.outbox


def test_email_is_not_an_additional_login_identifier(env):
    assert env.clients['user'].post('/api/v1/auth/login',json={'username':'user.a@demo.local','password':'123456'}).status_code == 401


def test_internal_apis_require_the_service_token(env):
    account=env.query('user',"SELECT id FROM accounts WHERE account_number='1020304050'")[0][0]
    assert env.clients['user'].get(f'/internal/accounts/{account}/debits/{uuid4()}').status_code == 403
    assert env.clients['tuition'].post(f'/internal/tuitions/{FEE_A}/reserve',json={'transaction_id':str(uuid4()),'expires_at':(env.payment.now()+timedelta(minutes=8)).isoformat()}).status_code == 403


def test_constraints_reject_negative_money_and_inconsistent_paid_state(env):
    with pytest.raises(psycopg2.IntegrityError):
        env.query('user',"UPDATE accounts SET balance=-1 WHERE account_number='1020304050'")
    with pytest.raises(psycopg2.IntegrityError):
        env.query('tuition',"UPDATE tuition_fees SET status='PAID',paid_by_transaction_id=NULL WHERE id=%s",(FEE_A,))
    with pytest.raises(psycopg2.IntegrityError):
        env.query('tuition',"UPDATE tuition_fees SET status='PROCESSING',reserved_by_transaction_id=NULL WHERE id=%s",(FEE_A,))
    assert env.query('user',"SELECT balance FROM accounts WHERE account_number='1020304050'")[0][0] == 15000000
