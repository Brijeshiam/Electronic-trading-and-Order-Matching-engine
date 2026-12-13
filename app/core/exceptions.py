"""Domain and application exceptions for PyExchange."""


class PyExchangeError(Exception):
    """Base exception for all PyExchange errors."""


class ValidationError(PyExchangeError):
    """Raised when input or domain validation fails."""


class InvalidSymbolError(ValidationError):
    """Raised when a trading symbol is unknown or invalid."""


class InvalidPriceError(ValidationError):
    """Raised when a price tick value is missing, invalid, or misaligned."""


class InvalidQuantityError(ValidationError):
    """Raised when a quantity is not a positive integer."""


class InvalidOrderError(ValidationError):
    """Raised when an order violates structural or rule constraints."""


class OrderNotFoundError(PyExchangeError):
    """Raised when an order ID cannot be found."""


class UnauthorizedOrderActionError(PyExchangeError):
    """Raised when a trader attempts an action on another trader's order."""


class OrderNotCancellableError(PyExchangeError):
    """Raised when an order cannot be cancelled in its current state."""


class PersistenceError(PyExchangeError):
    """Raised when persisting or reading state from the database fails."""


class IdempotencyConflictError(PyExchangeError):
    """Raised when an idempotency key is reused with a different request payload."""
