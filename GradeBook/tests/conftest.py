"""Общие фикстуры: отдельная БД, сессии, клиент и тестовые данные."""
import pytest
from werkzeug.security import generate_password_hash

from app import create_app, db, SUBJECTS


@pytest.fixture
def app(tmp_path):
    """Каждый тест получает собственную БД и каталог сессий."""
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-key-not-for-production",
            "DATABASE": str(tmp_path / "test.db"),
            "SESSION_FILE_DIR": str(tmp_path / "sessions"),
        },
        instance_path=tmp_path / "instance",
    )


@pytest.fixture
def client(app):
    """Отправляет запросы без запуска реального HTTP-сервера."""
    return app.test_client()


@pytest.fixture
def sample_data(app):
    """Два независимых пользователя, предметы и оценки для проверок."""
    with app.app_context():
        connection = db()
        users = {}
        subject_ids = {}
        for username in ("alice", "bob"):
            # Упрощённый хеш только для тестовых данных; регистрация
            password_hash = generate_password_hash(
                "test123", method="pbkdf2:sha256:1000"
            )
            users[username] = connection.execute(
                "INSERT INTO users(username,password_hash) VALUES (?,?)",
                (username, password_hash),
            ).lastrowid
            for name in SUBJECTS:
                sid = connection.execute(
                    "INSERT INTO subjects(user_id,name) VALUES (?,?)",
                    (users[username], name),
                ).lastrowid
                subject_ids[username, name] = sid

        history = subject_ids["alice", "История"]
        english = subject_ids["alice", "Английский язык"]
        other_history = subject_ids["bob", "История"]
        grade_ids = []
        for values in (
            (history, 5, "2026-12-01", "Контрольная"),
            (history, 3, "2026-12-02", "Ответ"),
            (english, 4, "2026-12-03", "Тест"),
            (other_history, 2, "2026-12-04", "Чужая оценка"),
        ):
            grade_ids.append(connection.execute(
                "INSERT INTO grades(subject_id,value,date,comment) VALUES (?,?,?,?)",
                values,
            ).lastrowid)
        connection.commit()

    return {
        "alice": users["alice"],
        "bob": users["bob"],
        "history": history,
        "english": english,
        "other_history": other_history,
        "grade_ids": grade_ids[:3],
        "other_grade": grade_ids[3],
    }


@pytest.fixture
def auth_client(client, sample_data):
    """Клиент, вошедший под тестовым пользователем Alice."""
    response = client.post(
        "/login", data={"username": "alice", "password": "test123"}
    )
    assert response.status_code == 302
    assert response.location == "/"
    return client


@pytest.fixture
def grade_payload(sample_data):
    """Валидные данные для создания или изменения оценки."""
    return {
        "subject_id": sample_data["history"],
        "value": 4,
        "date": "2026-12-18",
        "comment": "Новая оценка",
    }
