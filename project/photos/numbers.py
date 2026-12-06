"""Photo numbers as they come in a query or a path."""

# a photo number's digits at most; a longer run would not fit the column
NUMBER_DIGITS = 6


def is_number(text: str) -> bool:
    """ASCII digits only: "²" passes isdigit() but int() refuses it."""
    return text.isascii() and text.isdigit()


def numbers_in(text: str, most: int) -> list[int]:
    """The photo numbers in a comma-separated list, the first `most`; a part that
    is no number is left out."""
    parts = text.split(",")[:most]
    return [int(n) for n in parts if is_number(n) and len(n) <= NUMBER_DIGITS]


def label(number: int) -> str:
    """A photo's or a batch's number as the archive writes it: 0042."""
    return f"{number:04d}"
