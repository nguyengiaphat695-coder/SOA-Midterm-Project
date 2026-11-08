"""Full-stack HTTP, PostgreSQL and SMTP/Mailpit verification on FRESH demo data.
Run: docker compose --profile test run --build --rm http-tests
Changes demo balances/fees through public APIs. SQL reads are read-only.
"""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import uuid

import httpx
import psycopg2
from psycopg2.extensions import make_dsn, parse_dsn
import pytest

pytestmark = pytest.mark.skipif(os.getenv('RUN_HTTP_TESTS') != '1', reason='Requires fresh running HTTP stack; run http-tests explicitly')
ROOT=Path(__file__).resolve().parents[1]
BASE=os.getenv('BASE_URL','http://localhost:8080').rstrip('/')
MAIL=os.getenv('MAIL_URL',BASE+'/mail').rstrip('/')
FEE_A='c0eebc99-9c0b-4ef8-bb6d-6bb9bd380c33'
FEE_B='d0eebc99-9c0b-4ef8-bb6d-6bb9bd380d44'
FEE_C='e2eebc99-9c0b-4ef8-bb6d-6bb9bd380e88'
SERVICE_ROLES_SQL="""SELECT json_agg(role_row.*) FROM (
      SELECT rolname,rolsuper,has_database_privilege(rolname,'user_db','CONNECT') AS u,
             has_database_privilege(rolname,'tuition_db','CONNECT') AS t,
             has_database_privilege(rolname,'payment_db','CONNECT') AS p
      FROM pg_roles WHERE rolname IN ('user_service','tuition_service','payment_service')) AS role_row"""


def validate_service_roles(roles):
    expected={'user_service':[True,False,False], 'tuition_service':[False,True,False],
              'payment_service':[False,False,True]}
    assert isinstance(roles,list) and len(roles)==3, 'Expected three service role records'
    assert all(isinstance(role,dict) and {'rolname','rolsuper','u','t','p'} <= role.keys()
               for role in roles), 'Role query must return JSON objects, not booleans or incomplete records'
    assert {role['rolname'] for role in roles}==set(expected), 'Missing or duplicate service roles'
    for role in roles:
        assert role['rolsuper'] is False, 'Service role must not be superuser: '+role['rolname']
        actual=[role['u'],role['t'],role['p']]
        assert all(type(value) is bool for value in actual), 'Database privileges must be booleans'
        assert actual==expected[role['rolname']], 'Database CONNECT isolation failed: '+role['rolname']


def get(path,auth):
    r=httpx.get(BASE+path,headers=auth,timeout=15,trust_env=False)
    r.raise_for_status()
    return r.json()


def login(name):
    r=httpx.post(BASE+'/api/v1/auth/login',json={'username':name,'password':'123456'},timeout=15,trust_env=False)
    assert r.status_code==200,(r.status_code,r.text)
    return {'Authorization':'Bearer '+r.json()['accessToken']}


def make_payment(auth,fee):
    return httpx.post(BASE+'/api/v1/payments',headers={**auth,'Idempotency-Key':str(uuid.uuid4())},
                      json={'tuitionFeeId':fee},timeout=20,trust_env=False)


def get_otp(tx_id):
    for _ in range(30):
        listing=httpx.get(MAIL+'/api/v1/messages',params={'limit':100},timeout=10,trust_env=False)
        listing.raise_for_status()
        for message in listing.json().get('messages',[]):
            if 'OTP' not in message.get('Subject','').upper():continue
            r=httpx.get(MAIL+'/api/v1/message/'+message['ID'],timeout=10,trust_env=False)
            r.raise_for_status();body=r.json().get('Text','')
            if tx_id in body:
                code=re.search(r':\s*([0-9]{6})\s*\n',body)
                assert code,'Email lacks a six-digit OTP'
                return code.group(1)
        time.sleep(.2)
    raise AssertionError('No OTP email for transaction '+tx_id)


def send_otp(auth,tx_id):
    r=httpx.post(BASE+f'/api/v1/payments/{tx_id}/confirm',headers=auth,json={'acceptTerms':True},timeout=20,trust_env=False)
    assert r.status_code in (200,503),(r.status_code,r.text)
    for _ in range(30):
        tx=get('/api/v1/payments/'+tx_id,auth)
        if tx['status']=='OTP_SENT' and tx['otpSentAt']:
            return get_otp(tx_id)
        assert tx['status']=='OTP_SENT',tx
        time.sleep(.3)
    raise AssertionError('OTP delivery did not recover')


def verify(auth,tx_id,code):
    return httpx.post(BASE+f'/api/v1/payments/{tx_id}/verify-otp',headers=auth,json={'otp':code},timeout=30,trust_env=False)


def final(auth,tx_id):
    for _ in range(30):
        tx=get('/api/v1/payments/'+tx_id,auth)
        if tx['status'] in ('SUCCESS','FAILED','EXPIRED','REVIEW'):return tx
        time.sleep(.3)
    raise AssertionError('Payment remains in progress')


def test_same_account_double_spend():
    auth=login('nguyenvana')
    assert get('/api/v1/users/me',auth)['balance']==15000000,'Fresh v4 demo seed required'
    responses=[make_payment(auth,fee) for fee in (FEE_A,FEE_B)]
    assert all(r.status_code==201 for r in responses),[r.text for r in responses]
    ids=[r.json()['transactionId'] for r in responses]
    codes=[send_otp(auth,tx_id) for tx_id in ids]
    gate=threading.Barrier(2)
    def call(i):
        gate.wait(timeout=5)
        return verify(auth,ids[i],codes[i])
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(call,range(2)))
    payments=[final(auth,tx_id) for tx_id in ids]
    assert sorted(t['status'] for t in payments)==['FAILED','SUCCESS']
    winner=next(t for t in payments if t['status']=='SUCCESS')
    balance=get('/api/v1/users/me',auth)['balance']
    assert balance==15000000-winner['amount'] and balance>=0
    for tx in payments:
        fee=get('/api/v1/tuitions/'+tx['mssv'],auth)['tuitionFees'][0]
        assert fee['status']==('PAID' if tx['status']=='SUCCESS' else 'UNPAID')
    history=get('/api/v1/users/me/transactions?page=1&size=50',auth)['items']
    assert {t['transactionId']:t['status'] for t in history}=={t['transactionId']:t['status'] for t in payments}
    print('PASS CASE 1: one account, two competing payments; one SUCCESS, one FAILED; balance',balance)


def test_two_accounts_same_tuition():
    auths=[login('tranthib'),login('doquangd')]
    assert [get('/api/v1/users/me',a)['balance'] for a in auths]==[20000000,20000000]
    gate=threading.Barrier(2)
    def call(auth):
        gate.wait(timeout=5)
        return make_payment(auth,FEE_C)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(call,auths))
    assert sorted(r.status_code for r in responses)==[201,409],[(r.status_code,r.text) for r in responses]
    winner=next(i for i,r in enumerate(responses) if r.status_code==201)
    tx_id=responses[winner].json()['transactionId']
    code=send_otp(auths[winner],tx_id)
    r=verify(auths[winner],tx_id,code)
    assert r.status_code==200,(r.status_code,r.text)
    assert final(auths[winner],tx_id)['status']=='SUCCESS'
    balances=[get('/api/v1/users/me',a)['balance'] for a in auths]
    assert balances[winner]==11300000 and balances[1-winner]==20000000
    assert get('/api/v1/tuitions/523H0123',auths[winner])['tuitionFees'][0]['status']=='PAID'
    histories=[get('/api/v1/users/me/transactions?page=1&size=50',a)['items'] for a in auths]
    assert sum(t['status']=='SUCCESS' for rows in histories for t in rows)==1
    assert next(t for t in histories[winner] if t['transactionId']==tx_id)['status']=='SUCCESS'
    print('PASS CASE 2: two accounts, one fee; exactly one account debited; balances',balances)


def read_database(database,statement):
    base=os.getenv('TEST_DATABASE_URL')
    if base or os.getenv('TEST_DB_HOST'):
        dsn=parse_dsn(base) if base else dict(host=os.environ['TEST_DB_HOST'],port=os.getenv('TEST_DB_PORT','5432'),
              user=os.getenv('TEST_DB_USER','postgres'),password=os.environ['TEST_DB_PASSWORD'])
        dsn['dbname']=database
        with psycopg2.connect(make_dsn(**dsn),connect_timeout=5) as conn,conn.cursor() as cur:
            cur.execute(statement)
            return cur.fetchone()[0]
    if not shutil.which('docker'):
        raise RuntimeError('Database proof needs TEST_DB_HOST credentials or Docker CLI; use the http-tests service')
    r=subprocess.run(['docker','compose','--project-directory',str(ROOT),'exec','-T','postgres-db','psql',
                      '-U','postgres','-d',database,'-At','-c',statement],capture_output=True,text=True,check=True)
    return json.loads(r.stdout)


def prove_database_and_receipts():
    payments=read_database('payment_db',"""SELECT coalesce(json_agg(t),'[]'::json) FROM (
      SELECT id,payer_id,account_id,tuition_fee_id,amount,status FROM transactions) t""")
    debits=read_database('user_db',"""SELECT coalesce(json_agg(t),'[]'::json) FROM (
      SELECT transaction_id,payer_id,account_id,amount FROM account_debits) t""")
    accounts=read_database('user_db',"""SELECT coalesce(json_agg(t),'[]'::json) FROM (
      SELECT id,account_number,balance FROM accounts) t""")
    fees=read_database('tuition_db',"""SELECT coalesce(json_agg(t),'[]'::json) FROM (
      SELECT id,status,paid_by_transaction_id FROM tuition_fees) t""")
    ledger={d['transaction_id']:d for d in debits}; by_fee={f['id']:f for f in fees}
    successes=[p for p in payments if p['status']=='SUCCESS']
    assert len(successes)==len(debits)==2
    for payment in payments:
        if payment['status']=='SUCCESS':
            d=ledger[payment['id']]
            assert all(d[k]==payment[k] for k in ['payer_id','account_id','amount'])
            assert by_fee[payment['tuition_fee_id']]['paid_by_transaction_id']==payment['id']
            assert by_fee[payment['tuition_fee_id']]['status']=='PAID'
        else:assert payment['id'] not in ledger
    start={'1020304050':15000000,'1020304051':20000000,'1020304052':2000000,'1020304053':20000000}
    for account in accounts:
        spent=sum(d['amount'] for d in debits if d['account_id']==account['id'])
        assert account['balance']==start[account['account_number']]-spent and account['balance']>=0
    # The inner column "t" is a boolean. Explicit whole-row syntax avoids
    # json_agg(t) binding to that column instead of the derived table.
    roles=read_database('postgres',SERVICE_ROLES_SQL)
    validate_service_roles(roles)
    # Check receipt contents and the intended recipient after delivery acknowledgement.
    expected={p['id']:p for p in successes}
    received=set()
    targets={p['id']:get('/api/v1/users/me',login({'1020304050':'nguyenvana','1020304051':'tranthib','1020304053':'doquangd'}[
      next(a['account_number'] for a in accounts if a['id']==p['account_id'])]))['email'] for p in successes}
    for _ in range(30):
        listing=httpx.get(MAIL+'/api/v1/messages',params={'limit':100},timeout=10,trust_env=False)
        listing.raise_for_status()
        for item in listing.json().get('messages',[]):
            detail=httpx.get(MAIL+'/api/v1/message/'+item['ID'],timeout=10,trust_env=False)
            detail.raise_for_status(); message=detail.json(); text=message.get('Text','')
            for tx_id,p in expected.items():
                if tx_id in text and 'Thanh toán thành công' in text:
                    recipients=[a.get('Address','') for a in message.get('To',[])]
                    assert targets[tx_id] in recipients
                    assert f"{p['amount']:,} VND" in text
                    received.add(tx_id)
        if received==set(expected):break
        time.sleep(.3)
    assert received==set(expected),'Missing receipt or wrong recipient/content'
    print('PASS DATABASE PROOF: matching payment/debit/paid_by IDs, exact balances, isolated roles, receipt recipients/content')


def main(argv=None):
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--http-only',action='store_true',help='Skip direct SQL and receipt proof; result is HTTP ONLY')
    mode.add_argument('--proof-only',action='store_true',help='Check SQL and receipts on the existing two-case dataset without creating payments')
    args=parser.parse_args(argv)
    if args.proof_only:
        prove_database_and_receipts()
        print('DATABASE AND RECEIPT PROOF PASSED (existing data; payment cases not rerun).')
        return
    test_same_account_double_spend()
    test_two_accounts_same_tuition()
    if args.http_only:print('HTTP CHECKS PASSED; direct SQL/receipt proof NOT RUN')
    else:
        prove_database_and_receipts()
        print('ALL FULL-STACK CONCURRENCY CHECKS PASSED (HTTP + PostgreSQL + SMTP/Mailpit).')


if __name__=='__main__':
    main()
