"""Tests for server-issued memo format validation in payment_service/work_receipts.py."""
from payment_service.work_receipts import _is_valid_expected_memo, inspect_receipt


def test_valid_server_issued_memo_formats():
    valid = [
        "conway-work:" + "a" * 64,
        "ord_card_1795651200123",
        "ord_dev_0123456789ab",
        "x402:summary:abcd1234",
        "plot_0123456789ab",
        "plot_rent:plot_01",
        "chk_0123456789ab",
        "chk_x402_0123456789abcdef",
        "bb_0123456789ab",
        "auc_0123456789",
    ]
    for m in valid:
        assert _is_valid_expected_memo(m) is True, f"Expected valid memo: {m}"


def test_invalid_memo_formats_rejected_fail_closed():
    invalid = [
        "",
        "   ",
        "arbitrary-user-memo",
        "plot_rent:",
        "plot_short",
        "conway-work:tooshort",
        "x402:a b",
        "ord_card_bad-char!",
        "x402:" + "a" * 130,
    ]
    for m in invalid:
        assert _is_valid_expected_memo(m) is False, f"Expected invalid memo: {m}"

    # Verify inspect_receipt fails closed with invalid_memo_format before any RPC call
    from solders.signature import Signature
    valid_sig = str(Signature.from_bytes(b"\x01" * 64))
    diag = inspect_receipt(valid_sig, 1.0, "11111111111111111111111111111111", "arbitrary-user-memo")
    assert diag["ok"] is False
    assert diag["refusal_reason"] == "invalid_memo_format"
