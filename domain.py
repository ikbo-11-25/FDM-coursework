"""Домены данных и общие проверки входных значений."""

import re
from datetime import date

CATEGORIES = ("foundation", "practice", "advanced")
PASS_SCORE = 60


class ProjectError(ValueError):
    """Нарушение правила предметной области или формата данных."""


def text(value, field, min_size=1, max_size=100):
    if not isinstance(value, str):
        raise ProjectError(f"{field}: требуется строка")
    cleaned = value.strip()
    if not min_size <= len(cleaned) <= max_size:
        raise ProjectError(f"{field}: допустимая длина {min_size}..{max_size}")
    return cleaned


def identifier(value, field):
    code = text(value, field, 2, 24).upper()
    if len(code) > 24 or not re.fullmatch(r"[A-Z0-9]+(?:-[A-Z0-9]+)*", code):
        raise ProjectError(f"{field}: допустимы латинские буквы, цифры и дефис между частями")
    return code


def integer(value, field, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ProjectError(f"{field}: требуется целое число {low}..{high}")
    return value


def date_text(value, field):
    if isinstance(value, str):
        try:
            if date.fromisoformat(value).isoformat() == value:
                return value
        except ValueError:
            pass
    raise ProjectError(f"{field}: требуется календарная дата YYYY-MM-DD")


def category(value):
    if value not in CATEGORIES:
        raise ProjectError("category: допустимы " + ", ".join(CATEGORIES))
    return value


def email(value):
    if value is None or isinstance(value, str) and not value.strip():
        return None
    address = text(value, "email", max_size=254)
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
        raise ProjectError("email: ожидается адрес вида name@example.org")
    return address
