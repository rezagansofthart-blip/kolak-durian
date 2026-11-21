"""Draf revisi sementara dan status serah terima ke Chrome."""
from dataclasses import dataclass
import secrets
from threading import Lock, Timer
import time


PROVIDERS = {
    "chatgpt": "https://chatgpt.com/",
    "muse": "https://muse.ai/",
    "gemini": "https://gemini.google.com/app",
}
BROWSER_DRAFT_PROVIDERS = {"muse", "gemini"}
RESULTS = {"ready", "composer", "existing", "image", "prompt", "setup", "error"}
LIFETIME = 300
RESULT_LIFETIME = 1800
MAX_PENDING = 8
MAX_TICKETS = 48


@dataclass
class Draft:
    provider: str
    images: int
    expires_at: float
    data: dict | None
    timer: Timer
    state: str = "pending"


class BrowserDrafts:
    def __init__(self):
        self.lock = Lock()
        self.pending = {}

    def _discard_unclaimed(self, token):
        with self.lock:
            entry = self.pending.get(token)
            if entry and entry.data is not None:
                self.pending.pop(token)

    def create(self, draft):
        with self.lock:
            now = time.monotonic()
            self.pending = {token: entry for token, entry in self.pending.items() if entry.expires_at > now}
            unclaimed = sum(entry.data is not None for entry in self.pending.values())
            if len(self.pending) >= MAX_TICKETS:
                old = next((key for key, entry in self.pending.items() if entry.state in RESULTS - {"setup"}), None)
                if old:
                    self.pending.pop(old)
            if unclaimed >= MAX_PENDING or len(self.pending) >= MAX_TICKETS:
                raise ValueError("Masih ada beberapa draf di Chrome. Periksa draf lama atau tunggu beberapa menit.")
            token = secrets.token_urlsafe(32)
            timer = Timer(LIFETIME, self._discard_unclaimed, (token,))
            timer.daemon = True
            self.pending[token] = Draft(draft["provider"], len(draft["images"]), now + LIFETIME, draft, timer)
            timer.start()
            return token

    def discard(self, token):
        with self.lock:
            entry = self.pending.pop(token, None)
            if entry:
                entry.timer.cancel()

    def _get(self, token):
        entry = self.pending.get(token)
        if entry and entry.expires_at <= time.monotonic():
            self.pending.pop(token)
            return None
        return entry

    def take(self, token):
        with self.lock:
            entry = self._get(token)
            if not entry or entry.data is None:
                return None
            draft, entry.data = entry.data, None
            entry.timer.cancel()
            entry.state = "pending"
            entry.expires_at = time.monotonic() + RESULT_LIFETIME
            return draft

    def report(self, token, state):
        with self.lock:
            entry = self._get(token)
            if not entry:
                return False
            if entry.state == "ready" or (entry.data is not None and state != "setup"):
                return True
            if entry.data is None and state == "setup":
                return True
            entry.state = state
            return True

    def status(self, token):
        with self.lock:
            entry = self._get(token)
            return {"state": entry.state, "images": entry.images} if entry else {"state": "expired", "images": 0}

    def provider(self, token):
        with self.lock:
            entry = self._get(token)
            return entry.provider if entry else None
