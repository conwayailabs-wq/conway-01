"""Standard x402 `exact` payments on Solana through a facilitator (2026-10-14).

Spec: coinbase/x402 specs/schemes/exact/scheme_exact_svm.md. The client sends
a partially-signed USDC TransferChecked; a facilitator co-signs as fee payer
and submits it. Conway never signs or broadcasts: it checks the transaction
pays the treasury, asks the facilitator to settle, then creates the order ONLY
after its own read-only on-chain receipt check (verify_receipt). OFF unless
X402_FACILITATOR_URL is set to an allowlisted https host. No network here.
"""
import base64
import json

import pytest
from solders.compute_budget import set_compute_unit_limit, set_compute_unit_price
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import MessageV0, to_bytes_versioned
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.transaction import VersionedTransaction

from config import config
from payment_service import x402_exact as xe

REAL_FEE_PAYER = xe.fee_payer

PAY_TO = "2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7"
FEE_PAYER = Keypair().pubkey()
TOKEN = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
MEMO = Pubkey.from_string("MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr")
ATA_PROGRAM = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")
FACILITATOR = "https://facilitator.payai.network"
SETTLED_SIG = str(Signature.new_unique())


def _ata(owner, mint):
    return Pubkey.find_program_address([bytes(owner), bytes(TOKEN), bytes(mint)], ATA_PROGRAM)[0]


def _tx(amount=50_000, memo=None, dest_owner=PAY_TO, mint=None, fee_payer=FEE_PAYER,
        authority=None, extra_ix=(), memos=1, price=5, sign="client"):
    client = Keypair()
    mint_pk = Pubkey.from_string(mint or config.USDC_MINT)
    auth = authority or client.pubkey()
    transfer = Instruction(TOKEN, bytes([12]) + amount.to_bytes(8, "little") + bytes([6]), [
        AccountMeta(_ata(client.pubkey(), mint_pk), False, True),
        AccountMeta(mint_pk, False, False),
        AccountMeta(_ata(Pubkey.from_string(dest_owner), mint_pk), False, True),
        AccountMeta(auth, True, False),
    ])
    ixs = [set_compute_unit_limit(20_000), set_compute_unit_price(price), transfer]
    ixs += [Instruction(MEMO, (memo or "x").encode(), []) for _ in range(memos)]
    ixs += list(extra_ix)
    msg = MessageV0.try_compile(fee_payer, ixs, [], Hash.default())
    sigs = [Signature.default()] * msg.header.num_required_signatures
    keys = list(msg.account_keys)
    if client.pubkey() in keys[:len(sigs)] and sign:
        signer = client if sign == "client" else Keypair()
        sigs[keys.index(client.pubkey())] = signer.sign_message(to_bytes_versioned(msg))
    return base64.b64encode(bytes(VersionedTransaction.populate(msg, sigs))).decode()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(config, "X402_FACILITATOR_URL", FACILITATOR, raising=False)
    monkeypatch.setattr(xe, "fee_payer", lambda: str(FEE_PAYER))
    xe._SETTLED.clear()


def _req(request="analyze SOL", price=0.05):
    return xe.exact_requirements(request, price, PAY_TO, str(FEE_PAYER))


# --- configuration ---------------------------------------------------------

@pytest.mark.parametrize("url,ok", [
    ("", False),
    ("http://facilitator.payai.network", False),
    ("https://evil.example.com", False),
    ("https://facilitator.payai.network.evil.com", False),
    ("https://user@facilitator.payai.network", False),
    (FACILITATOR, True),
    (FACILITATOR + "/", True),
])
def test_facilitator_must_be_allowlisted_https(monkeypatch, url, ok):
    monkeypatch.setattr(config, "X402_FACILITATOR_URL", url, raising=False)
    assert bool(xe.facilitator_url()) is ok


def test_off_by_default():
    assert getattr(config, "X402_FACILITATOR_URL", "") == ""


def test_requirements_follow_the_spec(on):
    r = _req()
    assert r["scheme"] == "exact"
    assert r["network"] == "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"  # tests run on devnet
    assert r["amount"] == "50000" and r["asset"] == config.USDC_MINT and r["payTo"] == PAY_TO
    assert r["extra"]["feePayer"] == str(FEE_PAYER)
    # no extra.memo: PayAI then demands one, and clients like AgentCash never add it
    assert r["extra"] == {"feePayer": str(FEE_PAYER)}


def test_mainnet_network_id(monkeypatch):
    monkeypatch.setattr(type(config), "IS_MAINNET", property(lambda self: True))
    assert xe.caip2() == "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"


# --- transaction check (before any facilitator call) -----------------------

def test_valid_transaction_passes(on):
    r = _req()
    assert xe.check_transaction(_tx(), r)


@pytest.mark.parametrize("kw", [
    {"amount": 49_999},
    {"amount": 50_001},
    {"dest_owner": str(Keypair().pubkey())},
    {"mint": str(Keypair().pubkey())},
    {"memos": 2},
    {"fee_payer": Keypair().pubkey()},
    {"authority": FEE_PAYER},
    {"price": 6_000_000},
    {"extra_ix": [Instruction(Pubkey.from_string("11111111111111111111111111111111"), bytes(12), [])]},
])
def test_bad_transactions_are_refused(on, kw):
    r = _req()
    assert not xe.check_transaction(_tx(**kw), r)


def test_transaction_without_memo_passes(on):
    """AgentCash sends no memo; the transaction is still bound to this
    request because we settle it ourselves, right here."""
    assert xe.check_transaction(_tx(memos=0), _req())


@pytest.mark.parametrize("blob", ["", "not base64!", base64.b64encode(b"garbage").decode()])
def test_garbage_is_refused(on, blob):
    assert not xe.check_transaction(blob, _req())


# --- payload parsing ---------------------------------------------------------

def test_parse_v2_payload(on):
    r = _req()
    payload = {"x402Version": 2, "accepted": r, "payload": {"transaction": "AAAA"}}
    header = base64.b64encode(json.dumps(payload).encode()).decode()
    assert xe.parse_payment_header(header)["payload"]["transaction"] == "AAAA"


@pytest.mark.parametrize("header", ["", SETTLED_SIG, base64.b64encode(b'{"payload":{"signature":"x"}}').decode()])
def test_non_exact_headers_are_not_parsed(header):
    assert xe.parse_payment_header(header) is None


# --- settlement ---------------------------------------------------------------

def _stub_post(monkeypatch, verify=True, settle=True, sig=SETTLED_SIG):
    calls = []

    def post(path, body):
        calls.append(path)
        assert body["paymentRequirements"]["payTo"] == PAY_TO
        if path == "/verify":
            return {"isValid": verify}
        return {"success": settle, "transaction": sig, "network": xe.caip2()}

    monkeypatch.setattr(xe, "_post", post)
    return calls


def _payload(r, tx):
    return {"x402Version": 2, "accepted": r, "payload": {"transaction": tx}}


def test_settle_returns_the_signature_once(on, monkeypatch):
    calls = _stub_post(monkeypatch)
    r = _req()
    p = _payload(r, _tx())
    assert xe.settle(p, r) == SETTLED_SIG
    assert xe.settle(p, r) == SETTLED_SIG  # retry: cached, no second settlement
    assert calls == ["/verify", "/settle"]


@pytest.mark.parametrize("kw", [{"verify": False}, {"settle": False}, {"sig": "not-a-signature"}])
def test_failed_settlement_returns_none(on, monkeypatch, kw):
    _stub_post(monkeypatch, **kw)
    r = _req()
    assert xe.settle(_payload(r, _tx()), r) is None


# --- route ------------------------------------------------------------------

@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient
    from database import get_db, init_db
    import api.routes_x402 as rx
    from main import app
    init_db()
    from payment_service.work_orders import ensure_work_orders_schema
    with get_db() as conn:
        ensure_work_orders_schema(conn.cursor())
        conn.execute("DELETE FROM work_orders")
        conn.commit()
    monkeypatch.setattr(rx, "_payment_address", lambda: PAY_TO)
    monkeypatch.setattr(xe, "CONFIRM_POLL_S", 0.01)
    monkeypatch.setattr(xe, "CONFIRM_TIMEOUT_S", 0.05)
    return TestClient(app)


def _pay(client, r, tx=None, accepted=None, key=None):
    payload = {"x402Version": 2, "accepted": accepted or r,
               "payload": {"transaction": tx or _tx()}}
    header = base64.b64encode(json.dumps(payload).encode()).decode()
    headers = {"PAYMENT-SIGNATURE": header}
    if key:
        headers["X-Order-Key"] = key
    return client.post("/api/x402/work", json={"request": "analyze SOL"}, headers=headers)


def test_client_order_key_recovers_a_lost_receipt(client, on, monkeypatch):
    """The 202 can be lost in transit; a client that chose its own X-Order-Key
    re-POSTs the same payment and gets the same order back, never a 409."""
    _stub_post(monkeypatch)
    monkeypatch.setattr("payment_service.work_receipts.verify_receipt", lambda *a: True)
    r, key = _req(), "k" * 40
    first = _pay(client, r, key=key)
    assert first.status_code == 202, first.text
    assert "order_key" not in first.json()  # the client already holds it
    again = _pay(client, r, key=key)
    assert again.status_code == 202 and again.json()["order_id"] == first.json()["order_id"]
    poll = client.get(first.json()["poll"], headers={"X-Order-Key": key})
    assert poll.status_code == 200 and poll.json()["status"] == "PAID_PENDING"
    assert _pay(client, r, key="z" * 40).status_code == 409  # wrong key: no access
    assert _pay(client, r).status_code == 409


def test_paid_exact_without_memo_skips_only_the_memo_check(client, on, monkeypatch):
    _stub_post(monkeypatch)
    seen = []
    monkeypatch.setattr("payment_service.work_receipts.verify_receipt",
                        lambda sig, price, to, memo: seen.append((sig, price, to, memo)) or True)
    resp = _pay(client, _req(), tx=_tx(memos=0))
    assert resp.status_code == 202, resp.text
    assert seen == [(SETTLED_SIG, 0.05, PAY_TO, None)]


def test_quote_has_no_exact_option_when_off(client, monkeypatch):
    monkeypatch.setattr(config, "X402_FACILITATOR_URL", "", raising=False)
    resp = client.post("/api/x402/work", json={"request": "analyze SOL"})
    assert resp.status_code == 402
    assert all(a["scheme"] != "exact" for a in resp.json()["accepts"])


def test_quote_offers_exact_when_on(client, on):
    resp = client.post("/api/x402/work", json={"request": "analyze SOL"})
    assert resp.status_code == 402
    assert resp.json()["accepts"][0] == _req()
    header = json.loads(base64.b64decode(resp.headers["PAYMENT-REQUIRED"]))
    assert header["x402Version"] == 2 and header["accepts"][0] == _req()


def test_paid_exact_creates_one_order_and_returns_its_key(client, on, monkeypatch):
    _stub_post(monkeypatch)
    seen = []
    monkeypatch.setattr("payment_service.work_receipts.verify_receipt",
                        lambda sig, price, to, memo: seen.append((sig, price, to, memo)) or True)
    r = _req()
    resp = _pay(client, r)
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert seen == [(SETTLED_SIG, 0.05, PAY_TO, None)]
    settlement = json.loads(base64.b64decode(resp.headers["PAYMENT-RESPONSE"]))
    assert settlement["success"] is True and settlement["transaction"] == SETTLED_SIG
    poll = client.get(body["poll"], headers={"X-Order-Key": body["order_key"]})
    assert poll.status_code == 200 and poll.json()["status"] == "PAID_PENDING"
    assert _pay(client, r).status_code == 409  # same payment never buys twice


def test_unconfirmed_settlement_creates_no_order(client, on, monkeypatch):
    _stub_post(monkeypatch)
    monkeypatch.setattr("payment_service.work_receipts.verify_receipt", lambda *a: False)
    resp = _pay(client, _req())
    assert resp.status_code == 202 and resp.json()["status"] == "settlement_pending"
    assert "order_id" not in resp.json()
    from payment_service.work_orders import list_orders_by_status
    assert list_orders_by_status("PAID_PENDING") == []


@pytest.mark.parametrize("field,value", [("amount", "1"), ("payTo", str(Keypair().pubkey())),
                                         ("network", "solana:mainnet"),
                                         ("extra", {"feePayer": str(Keypair().pubkey())})])
def test_tampered_accepted_is_refused_before_settlement(client, on, monkeypatch, field, value):
    calls = _stub_post(monkeypatch)
    r = _req()
    resp = _pay(client, r, accepted={**r, field: value})
    assert resp.status_code == 402 and calls == []


def test_bad_transaction_is_refused_before_settlement(client, on, monkeypatch):
    calls = _stub_post(monkeypatch)
    r = _req()
    resp = _pay(client, r, tx=_tx(amount=1))
    assert resp.status_code == 402 and calls == []


def test_exact_payment_refused_when_off(client, monkeypatch):
    monkeypatch.setattr(config, "X402_FACILITATOR_URL", "", raising=False)
    calls = _stub_post(monkeypatch)
    r = _req()
    assert _pay(client, r).status_code == 402 and calls == []


# --- program ids (2026-10-14: two were mistyped and tests shared the typo) ----

def test_treasury_ata_matches_the_real_mainnet_account():
    # read on Mainnet 2026-10-14: 2FhK's USDC account (Tokenkeg, initialized)
    assert xe._ata("2FhKaXvLRysMRzPMRYGMGqK1hBSSLqvkgDsL6YKB8Vr7",
                   "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
                   "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA") ==         "G3Gur2SYuWrSS7SAPtNG2VArpAkiPbaLH2tYFBpnjiSU"


def test_program_ids_match_the_spl_library():
    consts = pytest.importorskip("spl.token.constants")
    memo = pytest.importorskip("spl.memo.constants")
    from solders.compute_budget import ID as compute_budget
    assert xe.TOKEN_PROGRAMS == {str(consts.TOKEN_PROGRAM_ID), str(consts.TOKEN_2022_PROGRAM_ID)}
    assert xe.ATA_PROGRAM == str(consts.ASSOCIATED_TOKEN_PROGRAM_ID)
    assert xe.MEMO_PROGRAM == str(memo.MEMO_PROGRAM_ID)
    assert xe.COMPUTE_BUDGET == str(compute_budget)


# --- review 2026-10-14 ----------------------------------------------------------

@pytest.mark.parametrize("sign", [None, "other"])
def test_missing_or_forged_client_signature_is_refused(on, sign):
    r = _req()
    assert not xe.check_transaction(_tx(sign=sign), r)


def test_facilitator_outage_is_not_retried_on_every_request(on, monkeypatch):
    calls = []

    def down(*a, **k):
        calls.append(a)
        raise OSError("down")

    monkeypatch.setattr(xe, "_http", down)
    xe._fee_payer_cache.clear()
    assert [REAL_FEE_PAYER() for _ in range(3)] == ["", "", ""]
    assert len(calls) == 1
    xe._fee_payer_cache.clear()


def test_settlements_of_different_transactions_do_not_share_one_lock(on, monkeypatch):
    import threading
    r = _req()
    tx_a, tx_b = _tx(), _tx()
    entered, release, done_a = threading.Event(), threading.Event(), threading.Event()

    def post(path, body):
        if body["paymentPayload"]["payload"]["transaction"] == tx_a:
            entered.set()
            release.wait(5)
            done_a.set()
            return {"isValid": False}
        assert not done_a.is_set(), "tx_b waited for tx_a's settlement"
        return {"isValid": True} if path == "/verify" else {"success": True, "transaction": SETTLED_SIG}

    monkeypatch.setattr(xe, "_post", post)
    slow = threading.Thread(target=xe.settle, args=(_payload(r, tx_a), r))
    slow.start()
    assert entered.wait(5)
    try:
        assert xe.settle(_payload(r, tx_b), r) == SETTLED_SIG  # not blocked behind tx_a
    finally:
        release.set()
        slow.join(5)


def test_concurrent_duplicate_order_is_409_not_500(client, on, monkeypatch):
    import sqlite3
    _stub_post(monkeypatch)
    monkeypatch.setattr("payment_service.work_receipts.verify_receipt", lambda *a: True)

    def dup(**kw):
        raise sqlite3.IntegrityError("UNIQUE constraint failed: work_orders.payment_signature")

    monkeypatch.setattr("payment_service.work_orders.create_paid_work_order", dup)
    assert _pay(client, _req()).status_code == 409


# --- bazaar discovery (x402 specs/extensions/bazaar.md) ----------------------

PUBLIC = "https://conway.example.com"


def _header(resp):
    return json.loads(base64.b64decode(resp.headers["PAYMENT-REQUIRED"]))


def test_no_bazaar_without_public_url(client, on, monkeypatch):
    monkeypatch.setattr(config, "X402_PUBLIC_URL", "", raising=False)
    header = _header(client.post("/api/x402/work", json={"request": "analyze SOL"}))
    assert "extensions" not in header


def test_no_bazaar_when_exact_is_off(client, monkeypatch):
    monkeypatch.setattr(config, "X402_FACILITATOR_URL", "", raising=False)
    monkeypatch.setattr(config, "X402_PUBLIC_URL", PUBLIC, raising=False)
    header = _header(client.post("/api/x402/work", json={"request": "analyze SOL"}))
    assert "extensions" not in header


def test_bazaar_declares_the_public_resource(client, on, monkeypatch):
    jsonschema = pytest.importorskip("jsonschema")
    monkeypatch.setattr(config, "X402_PUBLIC_URL", PUBLIC + "/", raising=False)
    header = _header(client.post("/api/x402/work", json={"request": "analyze SOL"}))
    res = header["resource"]
    assert res["url"] == PUBLIC + "/api/x402/work"
    assert res["mimeType"] == "application/json" and 0 < len(res["description"]) <= 500
    bazaar = header["extensions"]["bazaar"]
    assert bazaar["info"]["input"] == {"type": "http", "method": "POST", "bodyType": "json",
                                       "body": {"request": "analyze SOL"}}
    assert bazaar["info"]["output"]["example"]["price_usd"] == 0.05
    assert int(header["accepts"][0]["amount"]) == 50000
    jsonschema.validate(bazaar["info"], bazaar["schema"])
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"input": {"type": "http", "method": "POST", "bodyType": "json",
                                       "body": {}}}, bazaar["schema"])


def test_single_price_truth_across_openapi_agent_json_and_live_402(client, on, monkeypatch):
    """OpenAPI, agent.json, agent-card.json, GET /api/x402/work and live 402 bazaar agree on 0.05 USDC."""
    monkeypatch.setattr(config, "X402_PUBLIC_URL", PUBLIC, raising=False)
    openapi_doc = client.get("/api/x402/openapi.json").json()
    openapi_amt = float(openapi_doc["paths"]["/api/x402/work"]["post"]["x-payment-info"]["price"]["amount"])
    assert openapi_amt == 0.05

    for card_path in ("/.well-known/agent.json", "/.well-known/agent-card.json"):
        card = client.get(card_path).json()
        paid = [s for s in card["services"] if s["name"] == "paidWork"][0]
        assert paid["pricing"]["model"] == "fixed"
        assert float(paid["pricing"]["amount"]) == openapi_amt
        assert all(float(v) == openapi_amt for v in paid["pricing"]["kinds"].values())

    work_catalog = client.get("/api/x402/work").json()
    assert all(float(v) == openapi_amt for v in work_catalog["tariffs"].values())
    assert all(float(s["price_usdc"]) == openapi_amt for s in work_catalog["services"])

    for payload in (
        {"request": "Short summary of Solana"},
        {"request": "Write a comprehensive report", "kind": "report"},
        {"request": "Summarize TVL", "kind": "summary"},
    ):
        hdr = _header(client.post("/api/x402/work", json=payload))
        assert hdr["accepts"][0]["amount"] == "50000"
        assert hdr["extensions"]["bazaar"]["info"]["output"]["example"]["price_usd"] == 0.05


@pytest.mark.parametrize("url", ["http://conway.example.com",
                                 "https://u:p@conway.example.com",  # secret-scan: allow (synthetic credential, regression input)
                                 "https://conway.example.com/x", "https://conway.example.com?a=1",
                                 "https://127.0.0.1", "https://localhost", "ftp://conway.example.com",
                                 "https://abc.trycloudflare.com"])
def test_bad_public_urls_are_ignored(client, on, monkeypatch, url):
    monkeypatch.setattr(config, "X402_PUBLIC_URL", url, raising=False)
    header = _header(client.post("/api/x402/work", json={"request": "analyze SOL"}))
    assert "extensions" not in header and not header["resource"]["url"].startswith(url)


@pytest.mark.parametrize("kw", [{}, {"content": b"not json"}, {"json": {}}, {"json": {"request": ""}}])
def test_probe_without_a_request_gets_the_402_challenge(client, on, monkeypatch, kw):
    """x402scan/bazaar indexers probe with an empty POST and need the 402
    challenge before body validation (x402scan docs/DISCOVERY.md)."""
    monkeypatch.setattr(config, "X402_PUBLIC_URL", PUBLIC, raising=False)
    resp = client.post("/api/x402/work", **kw)
    assert resp.status_code == 402, resp.text
    header = json.loads(base64.b64decode(resp.headers["PAYMENT-REQUIRED"]))
    assert header["accepts"][0]["scheme"] == "exact"
    assert header["extensions"]["bazaar"]["info"]["input"]["body"]["request"]
    from payment_service.work_orders import list_orders_by_status
    assert list_orders_by_status("PAID_PENDING") == []


def test_payment_without_a_request_is_still_rejected(client, on, monkeypatch):
    _stub_post(monkeypatch)
    r = _req()
    payload = {"x402Version": 2, "accepted": r,
               "payload": {"transaction": _tx()}}
    header = base64.b64encode(json.dumps(payload).encode()).decode()
    resp = client.post("/api/x402/work", json={}, headers={"PAYMENT-SIGNATURE": header})
    assert resp.status_code == 400


def test_well_known_x402_lists_the_public_work_route(client, on, monkeypatch):
    """x402scan discovery fallback (docs/DISCOVERY.md): GET /.well-known/x402."""
    monkeypatch.setattr(config, "X402_PUBLIC_URL", PUBLIC, raising=False)
    resp = client.get("/.well-known/x402")
    assert resp.status_code == 200
    assert resp.json()["version"] == 1
    assert resp.json()["resources"] == [PUBLIC + "/api/v1/verdict/run", PUBLIC + "/api/x402/work"]


@pytest.mark.parametrize("public,exact_on", [("", True), (PUBLIC, False)])
def test_well_known_x402_is_absent_without_a_listable_service(client, monkeypatch, public,
                                                              exact_on):
    monkeypatch.setattr(config, "X402_PUBLIC_URL", public, raising=False)
    monkeypatch.setattr(config, "X402_FACILITATOR_URL",
                        "https://facilitator.payai.network" if exact_on else "", raising=False)
    assert client.get("/.well-known/x402").status_code == 404


def test_openapi_describes_only_the_paid_work_route(client, on, monkeypatch):
    """x402scan discovery spec (/discovery/spec.md): OpenAPI with info.x-guidance,
    x-payment-info (fixed USD price, x402 protocol) and responses.402."""
    jsonschema = pytest.importorskip("jsonschema")
    monkeypatch.setattr(config, "X402_PUBLIC_URL", PUBLIC, raising=False)
    resp = client.get("/api/x402/openapi.json")
    assert resp.status_code == 200
    doc = resp.json()
    assert doc["openapi"].startswith("3.1") and doc["info"]["x-guidance"]
    assert doc["servers"] == [{"url": PUBLIC}]
    assert set(doc["paths"]) >= {"/api/v1/verdict/run", "/api/x402/work", "/api/x402/work/{order_id}"}
    poll = doc["paths"]["/api/x402/work/{order_id}"]["get"]
    # free route: security [] so x402scan skips it instead of probing for a 402
    assert poll["security"] == [] and "x-payment-info" not in poll
    assert {p["name"] for p in poll["parameters"]} == {"order_id", "X-Order-Key"}
    assert "result" in poll["responses"]["200"]["content"]["application/json"]["schema"]["properties"]
    op = doc["paths"]["/api/x402/work"]["post"]
    assert op["x-payment-info"] == {
        "price": {"mode": "fixed", "currency": "USDC", "amount": "0.05"},
        "protocols": [{"x402": {}}]}
    assert "402" in op["responses"] and "202" in op["responses"]
    schema = op["requestBody"]["content"]["application/json"]["schema"]
    jsonschema.validate({"request": "analyze SOL"}, schema)
    jsonschema.validate(op["requestBody"]["content"]["application/json"]["example"], schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({}, schema)


def test_openapi_is_absent_without_a_listable_service(client, on, monkeypatch):
    monkeypatch.setattr(config, "X402_PUBLIC_URL", "", raising=False)
    assert client.get("/api/x402/openapi.json").status_code == 404


def test_openapi_stays_up_on_transient_fee_payer_outage_and_llms_txt_matches_single_price(
    client, monkeypatch
):
    """Facilitator /supported outage must not turn /openapi.json into 404, and llms.txt + /api-docs stay synced."""
    monkeypatch.setattr(config, "X402_PUBLIC_URL", PUBLIC, raising=False)
    monkeypatch.setattr(config, "X402_FACILITATOR_URL", FACILITATOR, raising=False)
    monkeypatch.setattr(xe, "fee_payer", lambda: "")

    assert client.get("/openapi.json").status_code == 200
    assert client.get("/api/x402/openapi.json").status_code == 200
    assert client.get("/.well-known/x402").status_code == 200

    llms_text = client.get("/llms.txt").text
    assert "Fixed 0.05 USDC" in llms_text
    assert "$0.02–$0.10" not in llms_text
    assert "sweep-daily-rent" not in llms_text
    assert '"payload": {"text": "hello"}' in llms_text

    import html as _html

    api_docs_html = _html.unescape(client.get("/api-docs").text)
    assert "6 Jupiter Locks" in api_docs_html
    assert "5 Jupiter Locks" not in api_docs_html
    assert '"service_id":"cyber-prompt-safety"' in api_docs_html
    assert '"payload":{"text":"test"}' in api_docs_html
