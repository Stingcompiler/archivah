"""R8: Arabic digits become Latin before comparing or storing."""

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def latin_digits(text: str) -> str:
    return text.translate(_DIGITS)


def login_name(text: str) -> str:
    """An e-mail address or a phone number, written one way."""
    text = latin_digits(text).strip().lower()
    return text if "@" in text else "".join(c for c in text if c not in " -()")
