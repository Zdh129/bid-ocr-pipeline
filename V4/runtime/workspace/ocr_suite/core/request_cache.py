"""Verified raw-response access over the existing budgeted collector ledger.

This module neither authenticates nor makes HTTP requests. All submissions must
use a callback that reserves and commits the SAME collector ledger. Raw response
copies are returned before any caller-specific crop/page coordinate mapping.
"""
from __future__ import annotations

from concurrent.futures import Future
from contextlib import contextmanager
import copy
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import threading
from typing import Callable


class ReceiptError(RuntimeError):
    pass


class MissingReceipt(ReceiptError):
    pass


class ReceiptIntegrityError(ReceiptError):
    pass


class UnresolvedRequest(ReceiptError):
    """An existing failed/pending/uncertain request must not be resubmitted."""


def json_hash(value) -> str:
    try:
        raw = json.dumps(value, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError):
        raise ReceiptIntegrityError("non-canonical JSON in receipt") from None
    return hashlib.sha256(raw).hexdigest()


def normalized_params(params: dict | None) -> dict[str, str]:
    if params is None:
        return {}
    if not isinstance(params, dict):
        raise TypeError("OCR parameters must be a dictionary")
    result = {}
    credentials = {"access_token", "apikey", "api_key", "secret_key", "secretkey",
                   "authorization", "client_secret", "client_id", "image", "pdf_file"}
    for key, value in params.items():
        if not isinstance(key, str) or key.lower() in credentials:
            raise ValueError("only OCR options belong in the request identity")
        if not isinstance(value, (str, int, float, bool)) or (
            isinstance(value, float) and not math.isfinite(value)
        ):
            raise ValueError("OCR form options must be finite scalar values")
        result[key] = str(value)
    return result


def request_identity(request: dict) -> tuple[str, dict]:
    endpoint = request.get("endpoint")
    digest = request.get("input_sha256")
    if not isinstance(endpoint, str) or not re.fullmatch(r"[A-Za-z0-9_]+", endpoint):
        raise ValueError("invalid endpoint identifier")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("invalid submitted-input SHA256")
    identity = {"input_sha256": digest, "endpoint": endpoint,
                "params": normalized_params(request.get("params"))}
    return json_hash(identity), identity


def identity_for_image(endpoint: str, params: dict, image_bytes: bytes):
    if endpoint not in {"general", "accurate"}:
        raise ValueError("candidate image cache supports the frozen V2 endpoints")
    if not isinstance(image_bytes, (bytes, bytearray, memoryview)) or not image_bytes:
        raise ValueError("the exact nonempty submitted image bytes are required")
    return request_identity({"endpoint": endpoint, "params": params,
                             "input_sha256": hashlib.sha256(bytes(image_bytes)).hexdigest()})


class LedgerReceiptCache:
    """Read verified receipts; coalesce misses through a budgeted callback.

    A miss callback receives (endpoint, normalized_params, exact_image_bytes).
    It must leave a successful raw response in state_dir/ledger.json and
    state_dir/responses/<key>.json using the existing collector. It may return
    that raw payload or None. No success or billed amount is invented here.
    """

    def __init__(self, state_dir: str | Path):
        self.state_dir = Path(state_dir).resolve()
        self._mutex = threading.RLock()
        self._flights: dict[str, Future] = {}
        self._ledger_stamp = None
        self._ledger = {"requests": {}}
        self._stats = {"hits": 0, "submission_callbacks": 0,
                       "coalesced_waiters": 0}

    @property
    def stats(self):
        with self._mutex:
            return dict(self._stats)

    def _increment(self, name):
        with self._mutex:
            self._stats[name] += 1

    @staticmethod
    def _json(path):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            raise ReceiptIntegrityError("unreadable collector JSON") from None

    def _snapshot(self):
        path = self.state_dir / "ledger.json"
        with self._mutex:
            try:
                stat = path.stat()
                stamp = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
            except FileNotFoundError:
                self._ledger_stamp = None
                self._ledger = {"requests": {}}
                return self._ledger
            if stamp != self._ledger_stamp:
                data = self._json(path)
                if not isinstance(data, dict) or not isinstance(data.get("requests"), dict):
                    raise ReceiptIntegrityError("invalid collector ledger shape")
                self._ledger, self._ledger_stamp = data, stamp
            return self._ledger

    def _read(self, key, identity, *, image):
        record = self._snapshot()["requests"].get(key)
        if record is None:
            return None
        if any(record.get(k) != v for k, v in identity.items()):
            raise ReceiptIntegrityError(f"ledger identity mismatch:{key}")
        if record.get("status") != "success":
            raise UnresolvedRequest(f"request not successful:{key}")
        path = self.state_dir / "responses" / (key + ".json")
        receipt = self._json(path)
        if receipt.get("identity") != identity or "payload" not in receipt:
            raise ReceiptIntegrityError(f"receipt identity mismatch:{key}")
        payload = receipt["payload"]
        if not isinstance(payload, (dict, list)):
            raise ReceiptIntegrityError(f"non-document success payload:{key}")
        digest = json_hash(payload)
        if digest != receipt.get("payload_sha256") or digest != record.get("response_sha256"):
            raise ReceiptIntegrityError(f"receipt payload hash mismatch:{key}")
        if isinstance(payload, dict) and payload.get("error_code"):
            raise ReceiptIntegrityError(f"success receipt contains API error:{key}")
        if image and (not isinstance(payload, dict) or not isinstance(payload.get("words_result"), list)):
            raise ReceiptIntegrityError(f"invalid image success payload:{key}")
        return copy.deepcopy(payload)

    def get_request(self, request: dict, *, verify_input=True):
        """Get a successful prepared request without doing any network work."""
        key, identity = request_identity(request)
        image = request.get("kind") != "docparser"
        if verify_input:
            path = request.get("image_path") if image else request.get("pdf_path")
            if not path:
                raise ValueError("prepared request lacks its submitted file")
            try:
                digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            except OSError:
                raise ReceiptIntegrityError(f"submitted input unavailable:{key}") from None
            if digest != identity["input_sha256"]:
                raise ReceiptIntegrityError(f"submitted input changed:{key}")
        result = self._read(key, identity, image=image)
        if result is None:
            raise MissingReceipt(f"no successful receipt:{key}")
        self._increment("hits")
        return result

    @contextmanager
    def _process_lock(self, key):
        folder = self.state_dir / "candidate_request_locks"
        folder.mkdir(parents=True, exist_ok=True)
        fd = os.open(folder / (key + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def execute_image(self, endpoint: str, params: dict, image_bytes: bytes,
                      call_fn: Callable | None):
        key, identity = identity_for_image(endpoint, params, image_bytes)
        try:
            existing = self._read(key, identity, image=True)
        except UnresolvedRequest:
            # A same-instance flight may still own this reservation. Join it
            # below, otherwise the locked reread stops without a second call.
            existing = None
        if existing is not None:
            self._increment("hits")
            return existing
        with self._mutex:
            flight = self._flights.get(key)
            owner = flight is None
            if owner:
                flight = Future()
                self._flights[key] = flight
            else:
                self._stats["coalesced_waiters"] += 1
        if not owner:
            return copy.deepcopy(flight.result())
        try:
            with self._process_lock(key):
                payload = self._read(key, identity, image=True)
                if payload is None:
                    if call_fn is None:
                        raise MissingReceipt(f"offline miss:{key}")
                    self._increment("submission_callbacks")
                    returned = call_fn(endpoint, dict(identity["params"]), bytes(image_bytes))
                    payload = self._read(key, identity, image=True)
                    if payload is None:
                        raise MissingReceipt(f"callback did not commit a verified receipt:{key}")
                    if returned is not None and json_hash(returned) != json_hash(payload):
                        raise ReceiptIntegrityError(f"callback returned mapped or different payload:{key}")
                else:
                    self._increment("hits")
            flight.set_result(copy.deepcopy(payload))
            return copy.deepcopy(payload)
        except BaseException as exc:
            flight.set_exception(exc)
            raise
        finally:
            with self._mutex:
                if self._flights.get(key) is flight:
                    del self._flights[key]


def execute_image(endpoint, params, image_bytes, call_fn, *, state_dir):
    """Convenience wrapper; keep a LedgerReceiptCache instance for metrics."""
    return LedgerReceiptCache(state_dir).execute_image(endpoint, params, image_bytes, call_fn)
