"""Shared EIP-712 signer for Aster V3 API.

Signs the URL-encoded request parameter string (in insertion order, with
nonce/user/signer appended) using the AsterSignTransaction EIP-712 domain.
The returned string is meant to be transmitted verbatim by the caller.
"""

import threading
import time
import urllib.parse
from typing import Any, Mapping, Optional

try:
    from eth_account.messages import encode_typed_data
    from eth_account import Account
    _HAS_ETH_ACCOUNT = True
except ImportError:
    _HAS_ETH_ACCOUNT = False


EIP712_DOMAIN = {
    "name": "AsterSignTransaction",
    "version": "1",
    "chainId": 1666,
    "verifyingContract": "0x0000000000000000000000000000000000000000",
}


def require_eth_account() -> None:
    """Raise RuntimeError with an install hint if eth_account is missing."""
    if not _HAS_ETH_ACCOUNT:
        raise RuntimeError(
            "aster-mcp v3 auth requires eth_account, install it with: "
            "pip install eth-account"
        )


_NONCE_LOCK = threading.Lock()
_LAST_NONCE: dict[str, int] = {}


def next_nonce(signer: str) -> int:
    """Return the next strictly increasing microsecond nonce for ``signer``.

    Shared process-wide across every EIP712Signer instance for the same
    signer address, so separate futures/spot clients cannot collide.
    """
    key = signer.strip().lower()
    with _NONCE_LOCK:
        now_us = time.time_ns() // 1000
        last = _LAST_NONCE.get(key, 0)
        nonce = now_us if now_us > last else last + 1
        _LAST_NONCE[key] = nonce
        return nonce


def is_nonce_rejection(status: Any, body: Any) -> bool:
    """True when an exchange response is a -1000 "Nonce used" rejection."""
    if status != 400:
        return False
    if not isinstance(body, Mapping):
        return False
    if body.get("code") != -1000:
        return False
    msg = body.get("msg")
    return isinstance(msg, str) and "nonce" in msg.lower()


class EIP712Signer:
    """EIP-712 signer for Aster V3 requests."""

    def __init__(self, signer: str, private_key: str, user: Optional[str] = None) -> None:
        self.signer = signer.strip()
        self.user = user.strip() if user is not None else None
        self._private_key = private_key.strip()
        if self._private_key and not self._private_key.startswith("0x"):
            self._private_key = "0x" + self._private_key
        self.last_nonce: Optional[int] = None

    def sign_params(
        self,
        params: Mapping[str, Any],
        *,
        include_user: bool = True,
        force_nonce: Optional[int] = None,
    ) -> str:
        """Return the signed, URL-encoded parameter string.

        Does not mutate ``params``. Builds a new ordered dict with the
        caller's params in original order, then ``nonce``, ``user`` (when
        ``include_user`` and ``self.user`` set), and ``signer``.

        When ``force_nonce`` is not None it is used instead of generating a
        fresh nonce. The nonce actually used is recorded on ``self.last_nonce``
        inside the same locked section where the nonce is decided.
        """
        require_eth_account()
        d = {k: str(v) for k, v in params.items()}
        if force_nonce is not None:
            nonce = int(force_nonce)
        else:
            nonce = next_nonce(self.signer)
        self.last_nonce = nonce
        d["nonce"] = str(nonce)
        if include_user and self.user is not None:
            d["user"] = self.user
        d["signer"] = self.signer

        encoded = urllib.parse.urlencode(list(d.items()))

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
        signed = Account.sign_message(message, private_key=self._private_key)
        return f"{encoded}&signature={signed.signature.hex()}"
