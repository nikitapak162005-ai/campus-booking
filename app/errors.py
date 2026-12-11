"""Domain errors. Services raise them; app.main turns them into JSON responses:
{"error": "<code>", "message": "...", "details": {...}}"""


class DomainError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, **details) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class Unauthorized(DomainError):
    status_code = 401
    code = "unauthorized"


class Forbidden(DomainError):
    status_code = 403
    code = "forbidden"


class NotFound(DomainError):
    status_code = 404
    code = "not_found"


class Conflict(DomainError):
    status_code = 409
    code = "conflict"


class SlotTaken(Conflict):
    code = "slot_taken"


class IdempotencyMismatch(DomainError):
    status_code = 422
    code = "idempotency_key_reused"


class RateLimited(DomainError):
    status_code = 429
    code = "rate_limited"
