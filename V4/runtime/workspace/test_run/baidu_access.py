"""Environment-only compatibility shim for archival collector imports.

Authentication is performed only when token() is explicitly called. The R7
live entry uses cloud.live_transport directly; no desktop key files are read.
"""
from pathlib import Path
import sys
import threading
import time

_RELEASE_ROOT = Path(__file__).resolve().parents[3]
if str(_RELEASE_ROOT) not in sys.path:
    sys.path.insert(0, str(_RELEASE_ROOT))
from cloud.live_transport import EnvironmentTokens

_tokens = EnvironmentTokens()
_lock = threading.Lock()


def token():
    with _lock:
        value = _tokens.get()
        return value, max(0.0, _tokens.expires_at - time.monotonic())
