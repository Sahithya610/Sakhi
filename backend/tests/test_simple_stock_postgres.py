"""Phase 15B. Guarded PostgreSQL, synthetic sessions, simulated Gemini responses."""
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from app.services.orders import OrderService
from tests.test_auth_postgres import BASE, browser, cfg, login, phone, writers
from tests.test_conversation_postgres import app_provider, flat_provider_for_activity
from tests.test_orders_postgres import terms


@pytest.fixture
def shop(browser, writers):
    client, box = browser
    identity, _ = login(client, box, phone())
    headers = {"X-CSRF-Token": identity["csrf_token"], "X-Timezone": "Asia/Kolkata"}

    def post(path, body, status=201):
        response = client.post(BASE + path, headers=headers, json=body)
        assert response.status_code == status, response.text
        return response.json()

    post("/businesses", {"name": "Synthetic Sarees"})
    product = post("/products", {"name": "Saree", "unit": "pieces"})
    assert client.put(BASE + "/businesses/me/opening-cash", headers=headers,
                      json={"opening_cash": "0"}).status_code == 200

    def ask(text, intent, url=None, body=None, **facts):
        if not url:
            message = post("/utterances", {"original_text": text, "language": "en-IN"})
            url = "/utterances/" + message["id"] + "/understand"
        instance, _ = flat_provider_for_activity(text, intent=intent, **facts)
        with app_provider(instance):
            return url, post(url, body or {}, 200)

    with writers() as db:
        yield client, headers, product["id"], OrderService(db, UUID(identity["user_id"])), post, ask


def test_saree_day_and_count(shop):
    client, headers, product, service, post, ask = shop
    def stock():
        return client.get(BASE + "/records/stock", headers=headers).json()

    assert Decimal(stock()["recorded"]["value"]) == 0
    order = service.check(terms(service))
    for kind, qty in [("opening_stock", "20"), ("production", "10")]:
        body = dict(product_id=product, kind=kind, quantity=qty, confirmed=True, idempotency_key=kind)
        event = post("/stock/confirm", body)
        assert post("/stock/confirm", body)["id"] == event["id"]
    post("/stock/confirm", dict(body, kind="opening_stock", idempotency_key="again"), 409)
    _, batch = ask("I sold 5 sarees for 2500 rupees cash today", "sale", quantity="5",
                   product_name="sarees", stated_total="2500", payment="cash", date_reference="today")
    sale, = batch["drafts"]
    path = "/drafts/" + sale["id"] + "/confirm"
    approval = dict(fields=sale["fields"], idempotency_key="sale")
    assert post(path, approval)["id"] == post(path, approval)["id"]
    post("/stock/confirm", dict(body, kind="damage", quantity="2", idempotency_key="damage"))
    report = stock()
    assert report["total"] == 4 and report["needs_order_check"]
    assert Decimal(report["recorded"]["value"]) == 23
    assert Decimal(report["produced"]) == 10 and Decimal(report["sold"]) == 5
    assert service.summary().available_cash.value == 2500
    assert service.reassess(order.order_id).available_stock.value == 23
    assert client.get(BASE + "/records").json()["total_events"] == 4
    _, count = ask("Actually, I only have 22 sarees left.", "stock_observation",
                   product_name="sarees", quantity="22")
    assert count["count_product_id"] == product and not count["drafts"]
    observation = dict(product_id=product, quantity=count["proposals"][0]["quantity"],
                       observed_at=datetime.now(UTC).isoformat())
    request = dict(require_new_check=True, observation=observation, idempotency_key="count")
    assert post("/reconciliations", request, 409)["error"]["code"] == "ambiguous_activity_time"
    post("/reconciliations", dict(request, counted_after_version=3), 409)
    review = post("/reconciliations", dict(request, counted_after_version=4))
    assert Decimal(review["discrepancy"]["value"]) == -1
    _, explanation = ask("I gifted one saree yesterday", "gift", product_name="saree",
                         quantity="1", date_reference="yesterday")
    ids = {"draft_ids": [explanation["drafts"][0]["id"]]}
    url = "/reconciliations/" + review["id"]
    assert client.put(BASE + url + "/explanations", headers=headers, json=ids).status_code == 200
    assert Decimal(stock()["recorded"]["value"]) == 23
    for _ in range(2):
        post(url + "/confirm", dict(ids, idempotency_key="correct"), 200)
    assert Decimal(stock()["recorded"]["value"]) == 22 and stock()["total"] == 5
    assert service.reassess(order.order_id).available_stock.value == 22
    assert service.summary().available_cash.value == 2500


def test_zero_stock_joint_review_and_receipt(shop):
    client, headers, product, service, post, ask = shop
    url, first = ask("I sold 5 sarees for 2500 rupees.", "sale", product_name="sarees", quantity="5",
                     stated_total="2500", payment="unknown")
    draft, = first["drafts"]
    key = draft["id"]
    _, complete = ask("Cash today", "sale", url, dict(pending_draft_id=key, revision=0, answer="Cash today"),
                      payment="cash", date_reference="today")
    assert complete["inventory"][key]["version"] == 0
    answer = "Yes, I had 20."
    _, reviewed = ask(answer, "stock_observation", url, dict(pending_draft_id=key, revision=1,
                      answer=answer, stock={"version": 0}), quantity="20")
    check = reviewed["inventory"][key]
    assert check["remaining"] == "15" and not service.events()
    assert reviewed["drafts"] == complete["drafts"]
    approval = dict(fields=reviewed["drafts"][0]["fields"], stock_review_id=check["review_id"],
                    idempotency_key="together")
    for _ in range(2):
        post("/drafts/" + key + "/confirm", approval)
    assert service.summary().recorded_inventory.value == 15 and service.summary().available_cash.value == 2500
    assert len(service.events()) == 2
    url, receipt = ask("I bought 15 more sarees.", "stock_received", product_name="sarees", quantity="15")
    draft, = receipt["drafts"]
    assert draft["missing_fields"] == ["occurred_at"]
    _, dated = ask("Today", "stock_received", url, dict(pending_draft_id=draft["id"], revision=0,
                   answer="Today"), date_reference="today")
    fields = dated["drafts"][0]["fields"]
    assert fields["amount"] is None and fields["product_id"] == product
    post("/drafts/" + draft["id"] + "/confirm", dict(fields=fields, idempotency_key="receipt"))
    assert service.summary().recorded_inventory.value == 30 and service.summary().available_cash.value == 2500


def test_stock_commands_and_undo(shop):
    client, headers, product, service, post, ask = shop

    def talk(text):
        source = post("/utterances", {"original_text": text, "language": "en-IN"})
        path = "/utterances/" + source["id"] + "/understand"
        body = {"quick_stock": True}
        result = post(path, body, 200)
        assert post(path, body, 200) == result
        return result

    def undo(result, status=201):
        key = result["stock_result"]["event_id"]
        return post("/events/" + key + "/reverse", {"stock_only": True, "idempotency_key": "undo-" + key}, status)

    assert Decimal(talk("I already have 20 sarees.")["stock_result"]["recorded"]) == 20
    order = service.check(terms(service))
    add = talk("Add 5 sarees.")
    assert Decimal(add["stock_result"]["recorded"]) == 25
    made = talk("I made 10 sarees today.")
    assert Decimal(made["stock_result"]["recorded"]) == 35
    assert undo(made)["id"] == undo(made)["id"]
    replay = post("/utterances/" + made["utterance_id"] + "/understand", {"quick_stock": True}, 200)
    assert replay["stock_result"]["reversed"] and Decimal(replay["stock_result"]["recorded"]) == 25
    for text in ("I already have 15 sarees.", "I have 15 in total"):
        assert talk(text)["count_product_id"] == product
    assert talk("How many sarees are left?")["answers"]
    _, batch = ask("I sold 5 sarees for 2500 rupees cash today", "sale", quantity="5",
                   product_name="sarees", stated_total="2500", payment="cash", date_reference="today")
    sale, = batch["drafts"]
    approved = post("/drafts/" + sale["id"] + "/confirm", dict(fields=sale["fields"], idempotency_key="sale"))
    assert undo(add, 409)["error"]["code"] == "stock_dependency"
    assert undo({"stock_result": {"event_id": approved["id"]}}, 409)["error"]["code"] == "not_stock_entry"
    report = client.get(BASE + "/records/stock", headers=headers).json()
    assert Decimal(report["recorded"]["value"]) == 20 and report["total"] == 5
    assert service.summary().available_cash.value == 2500
    assert service.reassess(order.order_id).available_stock.value == 20
