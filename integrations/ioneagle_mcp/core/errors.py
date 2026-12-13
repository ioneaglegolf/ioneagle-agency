"""Structured error codes. Every tool failure is a ToolError with one of these
codes; the runtime turns it into the error block of the response envelope."""
from __future__ import annotations

# code -> (retryable, http-ish class, meaning)
CODES = {
    "INVALID_INPUT": (False, "The input failed schema or business validation."),
    "PERMISSION_DENIED": (False, "The caller profile or agent matrix does not allow this tool."),
    "CREDENTIALS_MISSING": (False, "No credential is configured for this connector."),
    "CREDENTIALS_EXPIRED": (False, "The credential is expired or was rejected by the platform. The owner must renew it."),
    "CREDENTIALS_INSECURE": (False, "The credential file is readable by others or stored inside the repository."),
    "NOT_PROVISIONED": (False, "The platform API access does not exist yet (waitlist, no API, or not configured)."),
    "WRITES_DISABLED": (False, "Live writes are disabled for this connector or process. Use dry_run."),
    "APPROVAL_DENIED": (False, "The Layer 3 guard denied the action. See details.reasons."),
    "DUPLICATE": (False, "This execution key or identical payload was already executed or exists live."),
    "HUMAN_EXECUTION_REQUIRED": (False, "No API path exists; a work order was produced for the owner."),
    "RATE_LIMITED": (True, "Local or platform rate limit reached. Retry after details.retry_after_s."),
    "QUOTA_EXHAUSTED": (False, "A daily or monthly quota is used up."),
    "TIMEOUT": (True, "The platform did not answer in time."),
    "UPSTREAM_ERROR": (True, "The platform returned a server error."),
    "UPSTREAM_REJECTED": (False, "The platform rejected the request (validation, not found, forbidden)."),
    "OUTCOME_UNKNOWN": (False, "A write was sent but its result is unknown. Reconcile before any retry."),
    "OUTPUT_INVALID": (False, "The platform response did not match the declared output schema."),
    "INTERNAL": (False, "Unexpected error inside the integration layer."),
}


class ToolError(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None, retry_after_s: float | None = None):
        if code not in CODES:
            code = "INTERNAL"
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = details or {}
        if retry_after_s is not None:
            self.details["retry_after_s"] = round(float(retry_after_s), 1)

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "retryable": CODES[self.code][0], "details": self.details}
