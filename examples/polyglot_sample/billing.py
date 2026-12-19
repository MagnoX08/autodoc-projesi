"""Sample Python billing module for polyglot autodoc demo."""

from __future__ import annotations

from examples.polyglot_sample.validators import ensure_positive


def deprecated_decorator(fn):
    return fn


@deprecated_decorator
def calculate_invoice_total(
    subtotal: float,
    tax_rate: float = 0.18,
    discount: float = 0.0,
) -> float:
    if subtotal < 0:
        raise ValueError("Subtotal cannot be negative")
    ensure_positive(tax_rate)
    return round(subtotal * (1.0 + tax_rate) - discount, 2)


def double_amount(x: int) -> int: return x * 2


def stream_items(items: list[str]):
    for item in items:
        yield item.strip()


def stale_example(user_id: int) -> None:
    """Fetch user record.

    Args:
        old_user_id: Legacy identifier that was renamed.

    Returns:
        User dictionary.

    Raises:
        KeyError: Never actually raised here.
    """
    _ = user_id
