"""Check generated contracts, protected endpoints, schema validation and scope."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from conftest import load_service


@pytest.mark.parametrize('name', ['user', 'tuition', 'payment'])
def test_all_success_responses_have_a_schema_and_auth_schemes(name):
    module = load_service(name+'-service')
    doc = module.app.openapi()
    assert doc['components']['securitySchemes']['BearerJWT']['scheme'] == 'bearer'
    for path, methods in doc['paths'].items():
        for verb, operation in methods.items():
            for code, response in operation['responses'].items():
                if code.startswith('2'):
                    assert response['content']['application/json']['schema'], (verb, path, code)
            assert '503' in operation['responses']
            if path.startswith('/internal/'):
                assert operation['security'] == [{'ServiceToken': []}]
                assert '403' in operation['responses']
            elif path.startswith('/api/') and path != '/api/v1/auth/login':
                assert operation['security'] == [{'BearerJWT': []}]
                assert '401' in operation['responses']


@pytest.mark.parametrize('name,path', [
    ('user','/api/v1/users/me'), ('tuition','/api/v1/tuitions/523H0120'),
    ('payment','/api/v1/users/me/transactions')])
def test_missing_and_invalid_bearer_are_401_without_database(name,path):
    client = TestClient(load_service(name+'-service').app)
    assert client.get(path).status_code == 401
    assert client.get(path, headers={'Authorization': 'Bearer invalid'}).status_code == 401


def test_only_required_public_business_routes_exist():
    paths = {p for name in ['user','tuition','payment']
             for p in load_service(name+'-service').app.openapi()['paths'] if p.startswith('/api/')}
    assert paths == {'/api/v1/auth/login', '/api/v1/users/me', '/api/v1/users/me/transactions',
                     '/api/v1/tuitions/{mssv}', '/api/v1/payments',
                     '/api/v1/payments/{transaction_id}',
                     '/api/v1/payments/{transaction_id}/confirm',
                     '/api/v1/payments/{transaction_id}/verify-otp'}
    client = TestClient(load_service('payment-service').app)
    assert client.post(f'/api/v1/payments/{uuid4()}/cancel').status_code == 404


def test_payment_success_and_error_status_codes_are_documented():
    paths = load_service('payment-service').app.openapi()['paths']
    header=next(p for p in paths['/api/v1/payments']['post']['parameters'] if p['name']=='idempotency-key')
    assert header['required'] is True
    assert {'200','201','401','404','409','410','422','503'} <= set(paths['/api/v1/payments']['post']['responses'])
    assert {'200','401','403','404','409','410','422','429','503'} <= set(paths['/api/v1/payments/{transaction_id}/verify-otp']['post']['responses'])
    assert {'200','401','403','404','409','410','422','503'} <= set(paths['/api/v1/payments/{transaction_id}/confirm']['post']['responses'])


@pytest.mark.parametrize('name', ['user', 'tuition', 'payment'])
def test_database_role_config_handles_password_characters(name,monkeypatch):
    from psycopg2.extensions import parse_dsn
    password=r"demo @ ' \ $ password"
    monkeypatch.setenv('DATABASE_URL','')
    monkeypatch.setenv('DB_NAME',name+'_db')
    monkeypatch.setenv('DB_USER',name+'_service')
    monkeypatch.setenv('DB_PASSWORD',password)
    monkeypatch.setenv('DB_HOST','postgres-db')
    dsn=parse_dsn(load_service(name+'-service').DB_URL)
    assert dsn['dbname']==name+'_db' and dsn['user']==name+'_service'
    assert dsn['password']==password


@pytest.mark.parametrize('key', [None, 'short'])
def test_missing_or_short_idempotency_key_is_422_without_database(key,monkeypatch):
    from datetime import datetime,timedelta,timezone
    import jwt
    p=load_service('payment-service')
    secret='unit_only_valid_jwt_signing_secret_2026'
    monkeypatch.setattr(p,'JWT_SECRET',secret)
    token=jwt.encode({'sub':str(uuid4()),'exp':datetime.now(timezone.utc)+timedelta(minutes=5)},secret,algorithm='HS256')
    headers={'Authorization':'Bearer '+token}
    if key is not None:headers['Idempotency-Key']=key
    r=TestClient(p.app).post('/api/v1/payments',headers=headers,json={'tuitionFeeId':str(uuid4())})
    assert r.status_code==422
