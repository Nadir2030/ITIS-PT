"""Integration-тесты Flask: HTTP, права доступа, сессии и SQLite."""
import pytest
from werkzeug.security import check_password_hash

from app import db, SUBJECTS


def fetch_one(app, sql, params=()):
    """Считывает запись напрямую из тестовой БД для проверки результата."""
    with app.app_context():
        row = db().execute(sql, params).fetchone()
        return dict(row) if row is not None else None


def test_home_page_returns_html(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "GradeBook" in response.get_data(as_text=True)
    assert "Войдите или зарегистрируйтесь" in response.get_data(as_text=True)


def test_api_get_grades(auth_client, sample_data):
    response = auth_client.get("/api/grades")
    assert response.status_code == 200
    items = response.get_json()["items"]
    assert {item["id"] for item in items} == set(sample_data["grade_ids"])
    assert all(item["comment"] != "Чужая оценка" for item in items)


def test_missing_grade_returns_404(auth_client):
    response = auth_client.get("/api/grades/999999")
    assert response.status_code == 404
    assert response.get_json()["error"] == "Запись не найдена"


def test_register_creates_user_and_default_subjects(client, app):
    response = client.post("/register", data={
        "username": "  nadir  ", "password": "test123"
    })
    assert response.status_code == 302
    assert response.location == "/login"
    user = fetch_one(app, "SELECT * FROM users WHERE username=?", ("nadir",))
    assert user is not None
    assert user["password_hash"] != "test123"
    assert check_password_hash(user["password_hash"], "test123")
    with app.app_context():
        names = db().execute(
            "SELECT name FROM subjects WHERE user_id=?", (user["id"],)
        ).fetchall()
    assert {row["name"] for row in names} == set(SUBJECTS)


@pytest.mark.parametrize("username, password", [
    ("   ", "test123"),
    ("nadir", "12345"),
])
def test_register_rejects_invalid_data(client, app, username, password):
    response = client.post("/register", data={
        "username": username, "password": password
    })
    assert response.status_code == 200  # HTML-форма возвращается с ошибкой
    assert "Введите имя и пароль от 6 символов" in response.get_data(as_text=True)
    assert fetch_one(app, "SELECT COUNT(*) AS n FROM users")["n"] == 0


def test_login_rejects_wrong_password(client, sample_data):
    response = client.post("/login", data={
        "username": "alice", "password": "wrong"
    })
    assert response.status_code == 200
    assert "Неверное имя или пароль" in response.get_data(as_text=True)
    with client.session_transaction() as session:
        assert "user_id" not in session


def test_login_and_logout_session(auth_client, sample_data):
    # Дополнительное задание: проверяем реальное содержимое сессии.
    with auth_client.session_transaction() as session:
        assert session["user_id"] == sample_data["alice"]
        assert session["username"] == "alice"
    response = auth_client.post("/logout")
    assert response.status_code == 302
    assert response.location == "/"
    with auth_client.session_transaction() as session:
        assert "user_id" not in session
        assert "username" not in session
    assert auth_client.get("/api/grades").status_code == 401


def test_anonymous_cannot_access_api(client):
    response = client.get("/api/grades")
    assert response.status_code == 401
    assert response.get_json()["error"] == "Требуется вход"


def test_anonymous_redirected_to_login(client):
    response = client.get("/grades", follow_redirects=True)
    assert len(response.history) == 1
    assert response.history[0].status_code == 302
    assert response.request.path == "/login"
    assert "<h2>Вход</h2>" in response.get_data(as_text=True)


def test_api_post_grade_saves_to_database(auth_client, app, grade_payload):
    response = auth_client.post("/api/grades", json=grade_payload)
    assert response.status_code == 201
    result = response.get_json()
    assert result["value"] == 4
    assert result["subject"] == "История"
    saved = fetch_one(app, "SELECT * FROM grades WHERE id=?", (result["id"],))
    assert saved is not None
    assert all(saved[key] == value for key, value in grade_payload.items())


@pytest.mark.parametrize("field, bad_value", [
    ("value", 6),
    ("date", "2026-02-30"),
    ("subject_id", ""),
])
def test_api_post_invalid_grade_does_not_save(
    auth_client, app, grade_payload, field, bad_value
):
    before = fetch_one(app, "SELECT COUNT(*) AS n FROM grades")["n"]
    response = auth_client.post("/api/grades", json={
        **grade_payload, field: bad_value
    })
    assert response.status_code == 400
    assert response.get_json()["error"]
    assert fetch_one(app, "SELECT COUNT(*) AS n FROM grades")["n"] == before


def test_html_post_grade_and_redirect(auth_client, app, grade_payload):
    response = auth_client.post("/grades/add", data=grade_payload)
    assert response.status_code == 302
    assert response.location == "/grades"
    saved = fetch_one(app, "SELECT * FROM grades WHERE comment=?", ("Новая оценка",))
    assert saved is not None
    assert saved["value"] == 4
    page = auth_client.get("/grades")
    assert "Новая оценка" in page.get_data(as_text=True)


@pytest.mark.parametrize("method", ["GET", "PATCH", "DELETE"])
def test_cannot_access_foreign_grade(auth_client, app, sample_data, method):
    gid = sample_data["other_grade"]
    before = fetch_one(app, "SELECT * FROM grades WHERE id=?", (gid,))
    kwargs = {"json": {"value": 5}} if method == "PATCH" else {}
    response = auth_client.open(f"/api/grades/{gid}", method=method, **kwargs)
    assert response.status_code == 404
    assert response.get_json()["error"] == "Запись не найдена"
    assert fetch_one(app, "SELECT * FROM grades WHERE id=?", (gid,)) == before


def test_cannot_create_grade_for_foreign_subject(
    auth_client, app, grade_payload, sample_data
):
    before = fetch_one(app, "SELECT COUNT(*) AS n FROM grades")["n"]
    response = auth_client.post("/api/grades", json={
        **grade_payload, "subject_id": sample_data["other_history"]
    })
    assert response.status_code == 400
    assert "из вашего списка" in response.get_json()["error"]
    assert fetch_one(app, "SELECT COUNT(*) AS n FROM grades")["n"] == before


def test_api_put_updates_grade(auth_client, app, sample_data, grade_payload):
    gid = sample_data["grade_ids"][0]
    response = auth_client.put(f"/api/grades/{gid}", json=grade_payload)
    assert response.status_code == 200
    result = response.get_json()
    assert result["id"] == gid
    saved = fetch_one(app, "SELECT * FROM grades WHERE id=?", (gid,))
    assert saved is not None
    assert all(saved[key] == value for key, value in grade_payload.items())


def test_api_patch_only_changes_given_field(auth_client, app, sample_data):
    gid = sample_data["grade_ids"][0]
    before = fetch_one(app, "SELECT * FROM grades WHERE id=?", (gid,))
    response = auth_client.patch(f"/api/grades/{gid}", json={"value": 2})
    assert response.status_code == 200
    assert response.get_json()["value"] == 2
    assert fetch_one(app, "SELECT * FROM grades WHERE id=?", (gid,)) == {
        **before, "value": 2
    }


def test_api_delete_removes_grade(auth_client, app, sample_data):
    gid = sample_data["grade_ids"][0]
    response = auth_client.delete(f"/api/grades/{gid}")
    assert response.status_code == 200
    assert response.get_json()["message"] == "Удалено"
    assert fetch_one(app, "SELECT * FROM grades WHERE id=?", (gid,)) is None
    assert auth_client.get(f"/api/grades/{gid}").status_code == 404


def test_filter_sort_and_pagination(auth_client, sample_data):
    query = {
        "subject_id": sample_data["history"], "sort": "value",
        "order": "asc", "limit": 1,
    }
    first = auth_client.get("/api/grades", query_string={**query, "page": 1})
    second = auth_client.get("/api/grades", query_string={**query, "page": 2})
    assert first.status_code == second.status_code == 200
    a, b = first.get_json(), second.get_json()
    assert a["pages"] == b["pages"] == 2
    assert a["page"] == 1 and b["page"] == 2
    assert [a["items"][0]["value"], b["items"][0]["value"]] == [3, 5]
    assert all(item["subject_id"] == sample_data["history"]
               for item in a["items"] + b["items"])


def test_subject_detail_and_statistics(auth_client, sample_data):
    page = auth_client.get(f"/subjects/{sample_data['history']}")
    assert page.status_code == 200
    assert "Контрольная" in page.get_data(as_text=True)
    assert "Чужая оценка" not in page.get_data(as_text=True)
    stats = auth_client.get("/statistics")
    assert stats.status_code == 200
    assert "<td>История</td><td>2</td><td>4.0</td>" in stats.get_data(as_text=True)


def test_guestbook_like_is_unique_per_user(auth_client, app, sample_data):
    response = auth_client.post("/guestbook", data={"text": "  Привет!  "})
    assert response.status_code == 302
    assert response.location == "/guestbook"
    note = fetch_one(app, "SELECT * FROM notes WHERE text=?", ("Привет!",))
    assert note is not None
    assert note["user_id"] == sample_data["alice"]
    for _ in range(2):
        response = auth_client.post(f"/guestbook/{note['id']}/like")
        assert response.status_code == 302
    count = fetch_one(app, "SELECT COUNT(*) AS n FROM likes WHERE note_id=?", (note["id"],))
    assert count["n"] == 1
    page = auth_client.get("/guestbook")
    assert "Лайк (1)" in page.get_data(as_text=True)
