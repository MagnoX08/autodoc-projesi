"""Validation helpers."""


def ensure_positive(value: float) -> None:
    """`ensure_positive` işlevi (ensure positive).

    Args:
        value: `float` tipinde value değeri.

    Raises:
        ValueError: Raised during execution.
    """
    if value < 0:
        raise ValueError("Value must be non-negative")
