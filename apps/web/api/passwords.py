"""Password policy shared by the web API and local account recovery."""

MIN_PASSWORD_CHARACTERS = 12
MAX_PASSWORD_BYTES = 72


def password_supported(password: str) -> bool:
    try:
        byte_length = len(password.encode("utf-8"))
    except UnicodeEncodeError:
        return False
    return MIN_PASSWORD_CHARACTERS <= len(password) and byte_length <= MAX_PASSWORD_BYTES
