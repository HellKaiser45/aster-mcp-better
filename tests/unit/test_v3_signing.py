"""Unit tests for the shared EIP-712 signer."""

import urllib.parse

from eth_account import Account
from eth_account.messages import encode_typed_data

import aster_mcp.signing as signing
from aster_mcp.signing import EIP712Signer, EIP712_DOMAIN

TEST_KEY = "0x" + "11" * 32
TEST_SIGNER = Account.from_key(TEST_KEY).address
TEST_USER = "0x" + "aa" * 20


def _split_signed(signed_string):
    """Return (encoded_params, signature_hex) from a signed params string."""
    encoded, sig = signed_string.rsplit("&signature=", 1)
    return encoded, sig


def _keys(signed_string):
    encoded, _ = _split_signed(signed_string)
    return [k for k, _ in urllib.parse.parse_qsl(encoded)]


def test_signature_recovers_signer_address():
    signer = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=TEST_USER)
    signed_string = signer.sign_params({"symbol": "ASTERUSDT", "side": "BUY"})

    encoded, sig_hex = _split_signed(signed_string)
    typed_data = {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            "Message": [{"name": "msg", "type": "string"}],
        },
        "primaryType": "Message",
        "domain": EIP712_DOMAIN,
        "message": {"msg": encoded},
    }
    message = encode_typed_data(full_message=typed_data)
    recovered = Account.recover_message(message, signature=bytes.fromhex(sig_hex))
    assert recovered.lower() == TEST_SIGNER.lower()


def test_param_ordering_params_then_nonce_user_signer_signature():
    signer = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=TEST_USER)
    signed_string = signer.sign_params({"symbol": "ASTERUSDT", "side": "BUY"})
    keys = _keys(signed_string)
    assert keys == ["symbol", "side", "nonce", "user", "signer"]
    assert signed_string.count("&signature=") == 1


def test_include_user_false_omits_user():
    signer = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=TEST_USER)
    signed_string = signer.sign_params({"symbol": "ASTERUSDT"}, include_user=False)
    keys = _keys(signed_string)
    assert "user" not in keys
    assert "signer" in keys


def test_user_none_omits_user():
    signer = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=None)
    signed_string = signer.sign_params({"symbol": "ASTERUSDT"})
    keys = _keys(signed_string)
    assert "user" not in keys
    assert "signer" in keys


def test_url_encoding_happens():
    signer = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=TEST_USER)
    cid = "a b&c=d"
    signed_string = signer.sign_params(
        {"symbol": "ASTERUSDT", "newClientOrderId": cid}
    )
    encoded, _ = _split_signed(signed_string)
    # raw value with space and & must not appear verbatim
    assert "a b&c" not in encoded
    assert "a+b%26c%3Dd" in encoded
    values = dict(urllib.parse.parse_qsl(encoded))
    assert values["newClientOrderId"] == cid


def test_nonces_strictly_increasing_same_millisecond(monkeypatch):
    monkeypatch.setattr(signing, "_LAST_NONCE", {})
    monkeypatch.setattr(signing.time, "time", lambda: 1700000000.123)
    monkeypatch.setattr(signing.time, "time_ns", lambda: 1700000000123000000)
    signer = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=TEST_USER)
    nonces = []
    for _ in range(5):
        signer.sign_params({"symbol": "ASTERUSDT"})
        nonces.append(signer.last_nonce)
    assert all(b > a for a, b in zip(nonces, nonces[1:]))


def test_nonces_are_microsecond_timestamps(monkeypatch):
    monkeypatch.setattr(signing, "_LAST_NONCE", {})
    monkeypatch.setattr(signing.time, "time", lambda: 1700000000.123)
    monkeypatch.setattr(signing.time, "time_ns", lambda: 1700000000123000000)
    signer = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=TEST_USER)
    signer.sign_params({"symbol": "ASTERUSDT"})
    nonce = signer.last_nonce
    assert str(nonce).startswith("1700000000123")


def test_two_signers_same_address_frozen_clock_distinct_nonces(monkeypatch):
    monkeypatch.setattr(signing, "_LAST_NONCE", {})
    monkeypatch.setattr(signing.time, "time", lambda: 1700000000.123)
    monkeypatch.setattr(signing.time, "time_ns", lambda: 1700000000123000000)
    signer_a = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=TEST_USER)
    signer_b = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=TEST_USER)
    signer_a.sign_params({"symbol": "ASTERUSDT"})
    signer_b.sign_params({"symbol": "ASTERUSDT"})
    assert signer_a.last_nonce == 1700000000123000
    assert signer_b.last_nonce == 1700000000123001
    assert signer_b.last_nonce > signer_a.last_nonce


def test_two_signers_different_addresses_do_not_interfere(monkeypatch):
    monkeypatch.setattr(signing, "_LAST_NONCE", {})
    monkeypatch.setattr(signing.time, "time", lambda: 1700000000.123)
    monkeypatch.setattr(signing.time, "time_ns", lambda: 1700000000123000000)
    signer_a = EIP712Signer(
        signer="0x" + "aa" * 20, private_key=TEST_KEY, user=TEST_USER
    )
    signer_b = EIP712Signer(
        signer="0x" + "bb" * 20, private_key=TEST_KEY, user=TEST_USER
    )
    signer_a.sign_params({"symbol": "ASTERUSDT"})
    signer_b.sign_params({"symbol": "ASTERUSDT"})
    signer_a.sign_params({"symbol": "ASTERUSDT"})
    assert signer_a.last_nonce is not None
    # B starts from the frozen clock, unaffected by A's issued nonce
    assert signer_b.last_nonce == 1700000000123000
    # A's second nonce advances independently
    assert signer_a.last_nonce == 1700000000123001


def test_force_nonce_does_not_drag_shared_counter_backwards(monkeypatch):
    monkeypatch.setattr(signing, "_LAST_NONCE", {})
    monkeypatch.setattr(signing.time, "time", lambda: 1700000000.123)
    monkeypatch.setattr(signing.time, "time_ns", lambda: 1700000000123000000)
    signer = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=TEST_USER)
    signer.sign_params({"symbol": "ASTERUSDT"})
    first = signer.last_nonce
    signer.sign_params({"symbol": "ASTERUSDT"}, force_nonce=5)
    assert signer.last_nonce == 5
    signer.sign_params({"symbol": "ASTERUSDT"})
    assert signer.last_nonce == first + 1


def test_next_nonce_concurrent_threads_all_distinct():
    import threading

    addr = "0x" + "cc" * 20
    count = 32
    barrier = threading.Barrier(count)
    results = []
    lock = threading.Lock()

    def worker():
        barrier.wait()
        value = signing.next_nonce(addr)
        with lock:
            results.append(value)

    threads = [threading.Thread(target=worker) for _ in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == count
    assert len(set(results)) == count


def test_caller_dict_not_mutated():
    signer = EIP712Signer(signer=TEST_SIGNER, private_key=TEST_KEY, user=TEST_USER)
    params = {"symbol": "ASTERUSDT", "side": "BUY"}
    before = dict(params)
    signer.sign_params(params)
    assert params == before
