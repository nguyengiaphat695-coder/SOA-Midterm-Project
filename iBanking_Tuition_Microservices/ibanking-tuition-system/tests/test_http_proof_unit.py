"""Regression tests for proof-only routing and strict database role validation.

These tests simulate external I/O; SQL execution is verified separately.
"""
from copy import deepcopy
import importlib.util

import pytest

from conftest import ROOT


@pytest.fixture
def proof():
    spec = importlib.util.spec_from_file_location('http_proof_unit', ROOT/'tests/test_concurrency.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def instrument(proof, monkeypatch):
    events = []
    for name in ['test_same_account_double_spend', 'test_two_accounts_same_tuition',
                 'prove_database_and_receipts']:
        monkeypatch.setattr(proof, name, lambda name=name: events.append(name))
    return events


def test_proof_only_does_not_create_or_verify_payments(proof, monkeypatch, capsys):
    events = instrument(proof, monkeypatch)
    proof.main(['--proof-only'])
    assert events == ['prove_database_and_receipts']
    output = capsys.readouterr().out
    assert 'payment cases not rerun' in output
    assert 'ALL FULL-STACK' not in output


def test_default_runs_both_cases_then_database_proof(proof, monkeypatch, capsys):
    events = instrument(proof, monkeypatch)
    proof.main([])
    assert events == ['test_same_account_double_spend', 'test_two_accounts_same_tuition',
                      'prove_database_and_receipts']
    assert 'ALL FULL-STACK CONCURRENCY CHECKS PASSED' in capsys.readouterr().out


def test_http_only_does_not_claim_database_proof(proof, monkeypatch, capsys):
    events = instrument(proof, monkeypatch)
    proof.main(['--http-only'])
    assert events == ['test_same_account_double_spend', 'test_two_accounts_same_tuition']
    assert 'proof NOT RUN' in capsys.readouterr().out


def test_conflicting_modes_are_rejected(proof):
    with pytest.raises(SystemExit) as error:
        proof.main(['--http-only', '--proof-only'])
    assert error.value.code == 2


def test_failed_proof_is_not_reported_as_pass(proof, monkeypatch, capsys):
    def fail():
        raise AssertionError('Receipt recipient differs')
    monkeypatch.setattr(proof, 'prove_database_and_receipts', fail)
    with pytest.raises(AssertionError, match='Receipt recipient differs'):
        proof.main(['--proof-only'])
    assert 'PASSED' not in capsys.readouterr().out


def good_roles():
    return [
        {'rolname': 'user_service', 'rolsuper': False, 'u': True, 't': False, 'p': False},
        {'rolname': 'tuition_service', 'rolsuper': False, 'u': False, 't': True, 'p': False},
        {'rolname': 'payment_service', 'rolsuper': False, 'u': False, 't': False, 'p': True},
    ]


def test_three_isolated_non_superuser_roles_are_accepted(proof):
    proof.validate_service_roles(list(reversed(good_roles())))


def bad_role_cases():
    rows = good_roles()
    superuser = deepcopy(rows); superuser[0]['rolsuper'] = True
    cross_connect = deepcopy(rows); cross_connect[0]['t'] = True
    numeric = deepcopy(rows); numeric[0]['u'] = 1
    missing = deepcopy(rows); missing[0].pop('rolsuper')
    return [
        pytest.param([False, True, False], id='observed-json-column-collision'),
        pytest.param(None, id='empty-query'),
        pytest.param(rows[:2], id='missing-role'),
        pytest.param([rows[0], rows[0], rows[2]], id='duplicate-role'),
        pytest.param(superuser, id='superuser'),
        pytest.param(cross_connect, id='cross-database-connect'),
        pytest.param(numeric, id='numeric-instead-of-boolean'),
        pytest.param(missing, id='incomplete-record'),
    ]


@pytest.mark.parametrize('roles', bad_role_cases())
def test_malformed_or_unsafe_roles_fail(proof, roles):
    with pytest.raises(AssertionError):
        proof.validate_service_roles(roles)
