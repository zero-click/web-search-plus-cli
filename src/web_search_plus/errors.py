"""Stable, credential-free error messages for the CLI and Python callers."""

from dataclasses import dataclass

ERRORS = {
    "invalid_input": (2, "Invalid command input."),
    "configuration_missing": (3, "Required provider configuration is missing."),
    "configuration_invalid": (3, "The configuration could not be read or contains invalid settings."),
    "authentication_failed": (4, "The provider refused authentication or access."),
    "quota_exhausted": (5, "The provider reported insufficient quota or credits."),
    "rate_limited": (5, "The provider rate limit was reached."),
    "network_failure": (6, "The network request failed or timed out."),
    "budget_exhausted": (6, "The total time budget was exhausted."),
    "upstream_failure": (7, "The provider returned an error or an invalid response."),
    "source_unavailable": (8, "The source did not return readable content."),
    "source_not_found": (8, "The source reported that the page does not exist."),
    "source_unsafe": (8, "Extraction is limited to publicly routable HTTP(S) addresses."),
}


@dataclass(frozen=True)
class Attempt:
    provider: str
    code: str
    http_status: int | None = None

    def as_dict(self) -> dict:
        result = {"provider": self.provider, "code": self.code}
        if self.http_status is not None:
            result["http_status"] = self.http_status
        return result


class Failure(Exception):
    def __init__(
        self, code: str, *, http_status: int | None = None, required: tuple[str, ...] = (),
        attempts: tuple[Attempt, ...] = (),
    ):
        self.code = code
        self.exit_code, self.message = ERRORS[code]
        self.http_status = http_status
        self.required = required
        self.attempts = attempts
        super().__init__(self.message)

    def as_dict(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.required:
            error["required_env"] = list(self.required)
        if self.http_status is not None:
            error["http_status"] = self.http_status
        if self.attempts:
            error["attempts"] = [attempt.as_dict() for attempt in self.attempts]
        return {"error": error}
