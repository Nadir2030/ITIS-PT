"""Требования 4 декабря: SQL-поиск, сортировка, фильтры и права доступа."""
import pytest

from app import db


@pytest.mark.parametrize("query, expected_comments", [
    ("ИСТОРИЯ", {"Контрольная", "Ответ"}),
    ("контрольная", {"Контрольная"}),
    ("ТеСт", {"Тест"}),
    ("Чужая", set()),
    ("не существующий запрос", set()),
    ("%", set()),
    ("' OR 1=1 --", set()),
])
def test_search_by_subject_or_comment(auth_client, query, expected_comments):
    response = auth_client.get("/api/grades", query_string={"q": query})
    assert response.status_code == 200
    assert {row["comment"] for row in response.json["items"]} == expected_comments


@pytest.mark.parametrize("sort, order, expected", [
    ("value", "asc", [3, 4, 5]),
    ("value", "desc", [5, 4, 3]),
    ("date", "asc", [5, 3, 4]),
    ("date", "desc", [4, 3, 5]),
    ("subject", "asc", [4, 5, 3]),
    ("id", "desc", [4, 3, 5]),
    ("invalid SQL; DROP TABLE grades", "desc", [4, 3, 5]),
])
def test_grade_sorting(auth_client, sort, order, expected):
    response = auth_client.get("/api/grades", query_string={"sort": sort, "order": order})
    assert response.status_code == 200
    assert [row["value"] for row in response.json["items"]] == expected


def test_search_filter_sort_and_limit_are_executed_in_sql(auth_client, app, sample_data):
    statements = []
    with app.app_context():
        connection = db()
        connection.set_trace_callback(statements.append)
        try:
            response = auth_client.get("/api/grades", query_string={
                "q": "история", "subject_id": sample_data["history"],
                "value": "3", "sort": "value", "order": "asc", "limit": 1,
            })
        finally:
            connection.set_trace_callback(None)
    assert response.status_code == 200
    assert [row["comment"] for row in response.json["items"]] == ["Ответ"]
    assert response.json["pages"] == 1
    queries = [stmt.upper() for stmt in statements]
    assert any("LIKE" in stmt and "SUBJECTS.USER_ID=" in stmt
               and "GRADES.SUBJECT_ID=" in stmt and "GRADES.VALUE=" in stmt
               and "ORDER BY" in stmt and "LIMIT" in stmt and "OFFSET" in stmt
               for stmt in queries)


def test_combined_filters_never_return_foreign_records(auth_client, sample_data):
    response = auth_client.get("/api/grades", query_string={
        "subject_id": sample_data["other_history"], "q": "История", "value": 2,
    })
    assert response.status_code == 200
    assert response.json["items"] == []
    assert response.json["pages"] == 0


def test_empty_search_message_and_pagination_preserves_filters(auth_client):
    empty = auth_client.get("/grades", query_string={"q": "ничего_нет"})
    assert empty.status_code == 200
    assert "Ничего не найдено." in empty.get_data(as_text=True)
    page = auth_client.get("/grades", query_string={"q": "История", "limit": 1})
    html = page.get_data(as_text=True)
    assert "q=" in html and "page=2" in html and "limit=1" in html


def test_foreign_grade_html_edit_and_delete_denied(auth_client, app, sample_data):
    gid = sample_data["other_grade"]
    assert auth_client.get(f"/grades/{gid}/edit").status_code == 404
    assert auth_client.post(f"/grades/{gid}/edit", data={"value": 5}).status_code == 404
    assert auth_client.post(f"/grades/{gid}/delete").status_code == 404
    with app.app_context():
        assert db().execute("SELECT value FROM grades WHERE id=?", (gid,)).fetchone()[0] == 2


def test_foreign_grade_api_put_denied(auth_client, sample_data, grade_payload, app):
    gid = sample_data["other_grade"]
    response = auth_client.put(f"/api/grades/{gid}", json=grade_payload)
    assert response.status_code == 404
    assert response.json["error"] == "Запись не найдена"
    with app.app_context():
        assert db().execute("SELECT value FROM grades WHERE id=?", (gid,)).fetchone()[0] == 2


def test_guestbook_foreign_delete_forbidden_and_missing_not_found(auth_client, app, sample_data):
    with app.app_context():
        note_id = db().execute("INSERT INTO notes(user_id,text) VALUES (?,?)",
                               (sample_data["bob"], "Общее сообщение")).lastrowid
        db().commit()
    page = auth_client.get("/guestbook").get_data(as_text=True)
    assert "Общее сообщение" in page
    assert f"/guestbook/{note_id}/delete" not in page
    forbidden = auth_client.post(f"/guestbook/{note_id}/delete")
    assert forbidden.status_code == 403
    assert "Доступ запрещён" in forbidden.get_data(as_text=True)
    missing = auth_client.post("/guestbook/999999/delete")
    assert missing.status_code == 404
    assert "Запись не найдена" in missing.get_data(as_text=True)
    with app.app_context():
        assert db().execute("SELECT id FROM notes WHERE id=?", (note_id,)).fetchone() is not None


def test_own_guestbook_note_can_be_deleted(auth_client, app, sample_data):
    auth_client.post("/guestbook", data={"text": "Моя запись"})
    with app.app_context():
        note_id = db().execute("SELECT id FROM notes WHERE text=?", ("Моя запись",)).fetchone()[0]
    assert auth_client.post(f"/guestbook/{note_id}/delete").status_code == 302
    with app.app_context():
        assert db().execute("SELECT id FROM notes WHERE id=?", (note_id,)).fetchone() is None
