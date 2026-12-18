"""Unit-тесты отдельных функций: без БД и HTTP-запросов."""
import pytest

from app import valid_username, valid_password, parse_grade, validate_grade


@pytest.mark.parametrize("username, expected", [
    ("Nadir", True),
    ("  Nadir  ", True),
    ("", False),
    ("   ", False),
])
def test_valid_username(username, expected):
    assert valid_username(username) is expected


@pytest.mark.parametrize("password, expected", [
    ("", False),
    ("12345", False),  # на один символ меньше минимума
    ("123456", True),  # ровно минимальная длина
    ("long-password", True),
])
def test_valid_password_boundary(password, expected):
    assert valid_password(password) is expected


@pytest.mark.parametrize("value", [1, 5])
def test_parse_grade_accepts_boundary_values(value):
    data = {"subject_id": "1", "value": str(value),
            "date": "2026-12-18", "comment": "  Ответ  "}
    assert parse_grade(data) == (1, value, "2026-12-18", "Ответ")


@pytest.mark.parametrize("value", [0, 6, "abc", "", 4.5])
def test_parse_grade_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        parse_grade({"subject_id": 1, "value": value, "date": "2026-12-18"})


def test_parse_grade_rejects_impossible_date():
    with pytest.raises(ValueError, match="корректную дату"):
        parse_grade({"subject_id": 1, "value": 5, "date": "2026-02-30"})


def test_parse_grade_requires_documented_date_format():
    # Регрессия: раньше ISO-дата без дефисов незаметно принималась.
    with pytest.raises(ValueError, match="корректную дату"):
        parse_grade({"subject_id": 1, "value": 5, "date": "20261218"})


def test_parse_grade_default_comment():
    assert parse_grade({
        "subject_id": 2, "value": 4, "date": "2026-12-18"
    }) == (2, 4, "2026-12-18", "")


def test_validate_grade_rejects_foreign_subject(monkeypatch):
    # Подменяем функцию получения предметов, чтобы не обращаться к БД.
    monkeypatch.setattr("app.subjects", lambda: [{"id": 1}])
    with pytest.raises(ValueError, match="из вашего списка"):
        validate_grade({"subject_id": 2, "value": 4, "date": "2026-12-18"})
