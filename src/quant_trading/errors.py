"""Domain-specific exceptions for the V1.2 evidence core."""


class QuantTradingError(Exception):
    """Base error for the safety core."""


class SafetyViolation(QuantTradingError):
    """Raised when a configuration or action violates the paper-only contract."""


class FutureDataError(QuantTradingError):
    """Raised when data is not available at the requested decision time."""


class DataValidationError(QuantTradingError):
    """Raised when market data cannot safely drive a plan."""


class InsufficientHistoryError(DataValidationError):
    """Raised when a valid strategy lacks enough prior sessions to produce a signal."""


class DuplicateRunError(QuantTradingError):
    """Raised when a job for the same market session is already leased."""


class OrderSubmissionDisabled(SafetyViolation):
    """Raised by the V1.2 adapter if any caller attempts broker submission."""
