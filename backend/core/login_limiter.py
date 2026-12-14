"""Parola denemesi sınırı. Sayaçlar bellekte, işlem başına tutulur."""
import time

from fastapi import Request

BLOCKED_MESSAGE = "Çok fazla deneme. 15 dakika sonra tekrar deneyin."


class LoginLimiter:
    def __init__(self, max_attempts: int = 10, window_seconds: int = 900):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._failures: dict[str, list[float]] = {}
        self._next_sweep = 0.0

    def _recent(self, key: str, now: float) -> list[float]:
        return [t for t in self._failures.get(key, []) if now - t < self.window_seconds]

    def is_blocked(self, key: str) -> bool:
        return len(self._recent(key, time.monotonic())) >= self.max_attempts

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        if now >= self._next_sweep:
            self._next_sweep = now + self.window_seconds
            self._failures = {
                k: v for k, v in self._failures.items() if now - v[-1] < self.window_seconds
            }
        self._failures[key] = self._recent(key, now) + [now]

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)


login_limiter = LoginLimiter()  # adres + e-posta
email_limiter = LoginLimiter(max_attempts=50)  # yalnız e-posta


def _email_key(email: str) -> str:
    # 320: geçerli bir e-posta adresinin en uzun hali; daha uzunu bellekte tutulmaz.
    return email.strip().lower()[:320]


def client_key(request: Request, email: str) -> str:
    ip = request.headers.get("x-real-ip") or (request.client.host if request.client else "")
    return f"{ip[:64]}|{_email_key(email)}"


def is_login_blocked(request: Request, email: str) -> bool:
    return login_limiter.is_blocked(client_key(request, email)) or email_limiter.is_blocked(
        _email_key(email)
    )


def record_login_failure(request: Request, email: str) -> None:
    login_limiter.record_failure(client_key(request, email))
    email_limiter.record_failure(_email_key(email))


def reset_login(request: Request, email: str) -> None:
    login_limiter.reset(client_key(request, email))
    email_limiter.reset(_email_key(email))
