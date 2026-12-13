"""Errors crossing the application boundary."""


class IntegrationError(Exception):
    """A provider could not return a usable result. Never expose its message."""


class PortalError(Exception):
    """An expected failure with a public message and response code."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
