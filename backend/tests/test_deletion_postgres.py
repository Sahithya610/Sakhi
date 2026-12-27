"""Destructive scenarios only in the existing opt-in random sakhi_test schema."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select

from app.models import (
    AuthSession, Business, BusinessEvent, CostProfile, EventDraft, Order, OtpChallenge,
    Product, RateBucket, Reconciliation, StockObservation, User, Utterance,
)
from app.schemas.auth import OtpRequest
from app.schemas.business import OpeningCashConfirm, UtteranceCreate
from app.schemas.events import ReversalCreate
from app.services.auth import AuthService, token_hash
from app.services.ledger import LedgerError
from app.services.reconciliation import ReconciliationService
from app.services.transactions import LedgerService
from tests.test_auth_postgres import (
    BASE, IP, browser, cfg, cooldown_elapsed, issue, login, phone, writers,
)
from tests.test_integration_postgres import founder
from tests.test_ledger_postgres import post, prepare, setup_owner
from tests.test_orders_postgres import profile, terms
from tests.test_reconciliation_postgres import count

URL = BASE + "/users/me"
CONFIRM = {"confirmation": "DELETE MY ACCOUNT"}
OWNED = (Product, BusinessEvent, Utterance, EventDraft, CostProfile, Order,
         StockObservation, Reconciliation)


def erase(client, headers, body=CONFIRM):
    return client.request("DELETE", URL, json=body, headers=headers)


def test_guardrails(browser, writers):
    client, box = browser
    assert erase(client, {"X-User-ID": str(uuid4())}).status_code == 401
    identity, _ = login(client, box, phone())
    csrf = {"X-CSRF-Token": identity["csrf_token"]}
    assert erase(client, {}).status_code == 403
    assert erase(client, {"X-CSRF-Token": "invalid"}).status_code == 403
    assert erase(client, {**csrf, "Origin": "https://wrong.example"}).status_code == 403
    for body in (None, {}, {"confirmation": True}, {"confirmation": "delete"},
                 {**CONFIRM, "user_id": str(uuid4())}):
        assert erase(client, csrf, body).status_code == 422
    with writers() as db, db.begin():
        session = db.scalar(select(AuthSession).filter_by(user_id=UUID(identity["user_id"])))
        session.created_at = datetime.now(UTC) - timedelta(minutes=5)
    result = erase(client, csrf)
    assert result.status_code == 403 and result.json()["error"]["code"] == "reauthentication_required"
    assert client.get(BASE + "/auth/me").status_code == 200


def test_full_removal_cooldown_and_new_identity(founder, browser, cfg, writers):
    client, csrf, service = founder
    _, box = browser
    number = OtpRequest(phone_number=client.get(BASE + "/auth/me").json()["phone_number"])
    token = client.cookies.get("__Host-sakhi")
    owner = service.owner_id
    business_id = service.get_business().id
    service.initialize_cash(OpeningCashConfirm(opening_cash=100))
    original = post(service, "expense", amount=10)
    service.reverse(original.id, ReversalCreate(idempotency_key="reverse"))
    prepare(service, "expense", amount=9)
    service.put_profile(profile(service))
    service.check(terms(service))
    review = ReconciliationService(service.db, owner)
    review.observe(count(review, 0))
    with writers() as db:
        other = setup_owner(db)
        post(other, "expense", amount=2)
        other_events = other.events()
        auth = AuthService(db, cfg, box)
        with db.begin():
            challenge = db.scalar(select(OtpChallenge.id).filter_by(phone_number=number.phone_number))
            for model in OWNED:
                assert db.scalar(select(model.id).filter_by(business_id=business_id))
        cooldown_elapsed(db, challenge)
        verified = issue(auth, number)
        _, second_token = auth.verify(verified, IP)
        cooldown_elapsed(db, verified.challenge_id)
        pending = auth.request(number, IP)
        result = erase(client, {**csrf, "X-User-ID": str(other.owner_id)})
        assert result.status_code == 204 and result.content == b""
        assert "max-age=0" in result.headers["set-cookie"].lower()
        assert client.cookies.get("__Host-sakhi") is None
        assert box.take(pending.challenge_id) is None
        with pytest.raises(LedgerError) as invalid:
            auth.verify(verified, IP)
        assert invalid.value.code == "invalid_otp"
        assert erase(client, csrf).status_code == 401
        for old in (token, second_token):
            headers = {"Cookie": "__Host-sakhi=" + old}
            assert client.get(BASE + "/records", headers=headers).status_code == 401
            assert erase(client, {**headers, **csrf}).status_code == 401
        assert other.events() == other_events
        with db.begin():
            assert db.get(User, owner) is None and db.get(Business, business_id) is None
            assert db.scalar(select(AuthSession.id).filter_by(user_id=owner)) is None
            assert db.scalar(select(OtpChallenge.id).filter_by(phone_number=number.phone_number)) is None
            for model in OWNED:
                assert db.scalar(select(model.id).filter_by(business_id=business_id)) is None
            key = auth.digest("limit:request-phone", number.phone_number)
            assert db.scalar(select(RateBucket.hits).filter_by(key_hash=key)) == 3
        assert client.post(BASE + "/auth/request-otp", json=number.model_dump()).status_code == 429
        with db.begin():
            marker = auth.digest("limit:deleted-resend", number.phone_number)
            db.scalar(select(RateBucket).filter_by(key_hash=marker)).window_start = (
                datetime.now(UTC) - timedelta(seconds=1))
        fresh, _ = login(client, box, number)
        assert fresh["user_id"] != str(owner) and fresh["onboarding_required"]
        assert client.get(BASE + "/records").status_code == 404
        assert erase(client, {"X-CSRF-Token": fresh["csrf_token"]}).status_code == 204


def test_foreign_confirmation_blocks_deletion(founder, writers):
    client, csrf, service = founder
    with writers() as db:
        other = setup_owner(db)
        other_id = other.get_business().id
        with db.begin():
            row = db.get(Business, other_id)
            row.opening_cash = 42
            row.opening_cash_confirmed_at = datetime.now(UTC)
            row.opening_cash_confirmed_by = service.owner_id
        response = erase(client, csrf)
        assert response.status_code == 409 and response.json()["error"]["code"] == "account_conflict"
        assert other.get_business().opening_cash == 42
        assert client.get(BASE + "/records").status_code == 200


def test_rollback_at_last_delete(founder, browser, writers, cfg):
    client, _, service = founder
    post(service, "expense", amount=3)
    before = service.events()
    token = client.cookies.get("__Host-sakhi")
    number = client.get(BASE + "/auth/me").json()["phone_number"]
    with writers() as db:
        @event.listens_for(db, "do_orm_execute")
        def interrupt(state):
            if state.is_delete and state.statement.table.name == "users":
                raise RuntimeError("injected failure")

        with pytest.raises(RuntimeError, match="injected failure"):
            AuthService(db, cfg, browser[1]).delete_account(token)
        with db.begin():
            assert db.scalar(select(OtpChallenge.id).filter_by(phone_number=number))
            assert db.scalar(select(AuthSession.id).filter_by(token_hash=token_hash(token)))
    assert client.get(BASE + "/auth/me").status_code == 200
    assert service.events() == before


def test_concurrent_delete_and_business_write(founder, browser, writers, cfg):
    client, _, service = founder
    token = client.cookies.get("__Host-sakhi")
    owner = service.owner_id
    business_id = service.get_business().id
    barrier = Barrier(3, timeout=10)

    def operation(write):
        with writers() as db:
            barrier.wait()
            try:
                if write:
                    LedgerService(db, owner).save_utterance(UtteranceCreate(original_text="Test"))
                else:
                    AuthService(db, cfg, browser[1]).delete_account(token)
                return 204
            except LedgerError as exc:
                return exc.status

    with ThreadPoolExecutor(max_workers=3) as pool:
        first, second, write = pool.map(operation, [False, False, True])
    assert sorted([first, second]) == [204, 401]
    assert write in (204, 404)
    with writers() as db, db.begin():
        assert db.get(Business, business_id) is None and db.get(User, owner) is None
        assert db.scalar(select(Utterance.id).filter_by(business_id=business_id)) is None
