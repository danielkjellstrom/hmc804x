"""Exceptions."""

from __future__ import annotations

import builtins


class HMCError(Exception):
    """Base class for errors raised by this package."""


class ConnectionError(HMCError, builtins.ConnectionError):
    """The supply could not be reached, or the link dropped."""


class TimeoutError(HMCError, builtins.TimeoutError):
    """The supply did not answer in time."""


class ValidationError(HMCError, ValueError):
    """An argument was rejected before anything was sent."""


class InstrumentError(HMCError):
    """The supply reported errors in its queue (SYSTem:ERRor?)."""

    def __init__(self, errors: list[tuple[int, str]], command: str | None = None) -> None:
        self.errors = list(errors)
        self.command = command
        detail = "; ".join(f"{code}: {msg}" for code, msg in self.errors)
        where = f" after {command!r}" if command else ""
        super().__init__(f"Supply reported error(s){where}: {detail}")
