# GradeBook
Учебный электронный дневник на Flask и SQLite. HTML без CSS и JavaScript.

## Запуск (macOS)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```
Открыть http://127.0.0.1:5000 и зарегистрироваться. Пять предметов создаются автоматически, оценки добавляются вручную. База instance/gradebook.db создаётся автоматически. Гостевая книга общая, оценки личные. Пароль от 6 символов. Один лайк на пользователя и запись.

## API
После входа с cookie сессии: GET/POST /api/grades, GET/PUT/PATCH/DELETE /api/grades/<id>, GET /api/subjects. Поля оценки: subject_id, value (1–5), date (YYYY-MM-DD), comment. Фильтры: subject_id, sort (date/value/subject/id), order (asc/desc), page, limit.

Для проверки API запустить python client.py в другом терминале при работающем сервере. Тест создаёт отдельного пользователя.

Локальный учебный проект, не для публичного развёртывания: debug включён, CSRF-защита не реализована. Старые данные гостевой книги не импортируются.

## Автоматизированное тестирование (pytest)

Для запуска тестов Python 3.12 подходит. Сначала установите зависимости
в виртуальном окружении (см. команды выше), затем из папки GradeBook:

```bash
python -m pip install -r requirements.txt
python -m pytest -v
```

Сервер запускать не нужно. Чтобы запустить только определённые тесты:

```bash
python -m pytest tests/test_unit.py -v
python -m pytest tests/test_routes.py -v
python -m pytest -v -k login
```

Результат проверки: **44 passed** (19 unit-сценариев и 25 сценариев
тестирования маршрутов с учётом параметризации).

### Изоляция данных

В `app.py` функция `create_app()` создаёт Flask-приложение с переданной
конфигурацией. Обычный запуск `python app.py` по-прежнему использует
`instance/gradebook.db`. Импорт модуля не создаёт БД.

Фикстура `app(tmp_path)` задаёт TESTING=True, собственный файл
`test.db` и отдельный каталог сессий внутри уникальной временной папки
pytest. Настройки применяются до инициализации базы и Flask-Session.
Каждый тест имеет собственное приложение и БД. Боевая БД, оценки и
пользовательские файлы не используются. `current_app` позволяет функциям
работать с конфигурацией именно текущего приложения.

Фикстуры из `tests/conftest.py`:

| Фикстура | Назначение |
|---|---|
| app | Создаёт приложение с временной БД и сессиями. |
| client | Возвращает app.test_client() для запросов без сервера. |
| sample_data | Наполняет тестовую SQLite двумя пользователями, их предметами и оценками. |
| auth_client | Выполняет вход в систему под Alice, сохраняет cookie сессии клиента. |
| grade_payload | Возвращает корректный набор данных для оценки. |

Фикстуры имеют стандартную область действия function: отдельный экземпляр
для каждого тестового сценария, в том числе параметризованного. Соединения
SQLite закрываются при завершении контекста приложения.

### Unit-тесты (tests/test_unit.py)

| Тест | Проверка |
|---|---|
| test_valid_username | Пустое имя, пробелы, нормальное имя. |
| test_valid_password_boundary | Минимальная длина пароля: 5 и 6 символов, пустой и длинный пароль. |
| test_parse_grade_accepts_boundary_values | Оценки 1 и 5 допустимы; пробелы комментария удаляются. |
| test_parse_grade_rejects_invalid_values | 0, 6, строка, пустое значение и дробная оценка отклоняются. |
| test_parse_grade_rejects_impossible_date | Несуществующая календарная дата отклоняется. |
| test_parse_grade_requires_documented_date_format | Дата без дефисов отклоняется (регрессия). |
| test_parse_grade_default_comment | Необязательный комментарий по умолчанию пуст. |
| test_validate_grade_rejects_foreign_subject | Предмет из чужого списка отклоняется; monkeypatch подменяет получение предметов без обращения к БД. |

### Эндпоинты (tests/test_routes.py)

| Тест | Ожидаемое поведение |
|---|---|
| test_home_page_returns_html | GET / — 200 и HTML главной страницы. |
| test_api_get_grades | GET /api/grades — только свои оценки. |
| test_missing_grade_returns_404 | Несуществующая запись — 404 и JSON с ошибкой. |
| test_register_creates_user_and_default_subjects | POST /register — 302, хеш пароля и пять предметов в БД. |
| test_register_rejects_invalid_data | Неудачная регистрация — сообщение об ошибке, БД не изменяется. |
| test_login_rejects_wrong_password | Неверный пароль — ошибка и отсутствие user_id в сессии. |
| test_login_and_logout_session | Вход заполняет сессию, выход очищает, API снова возвращает 401. |
| test_anonymous_cannot_access_api | Без авторизации API возвращает 401 и JSON с ошибкой. |
| test_anonymous_redirected_to_login | Без входа HTML-маршрут перенаправляет на /login. |
| test_api_post_grade_saves_to_database | POST — 201, ответ и все поля совпадают с записью в SQLite. |
| test_api_post_invalid_grade_does_not_save | Некорректный POST — 400, количество записей не меняется. |
| test_html_post_grade_and_redirect | HTML-форма сохраняет оценку, перенаправляет на список, запись видна на странице. |
| test_cannot_access_foreign_grade | GET/PATCH/DELETE чужой оценки — 404, запись не меняется. |
| test_cannot_create_grade_for_foreign_subject | Оценка для чужого предмета — 400, запись не создаётся. |
| test_api_put_updates_grade | Полное изменение оценки, состояние SQLite соответствует запросу. |
| test_api_patch_only_changes_given_field | PATCH меняет только переданное поле. |
| test_api_delete_removes_grade | DELETE удаляет запись из БД, дальнейший GET — 404. |
| test_filter_sort_and_pagination | Фильтр по предмету, порядок оценок и разбивка на страницы. |
| test_subject_detail_and_statistics | Отображаются собственные оценки и верный средний балл. |
| test_guestbook_like_is_unique_per_user | Запись гостевой книги сохраняется, два лайка дают один голос. |

### Возможности pytest и дополнительное задание

- `assert` сравнивает фактический результат с ожидаемым.
- `@pytest.fixture` готовит данные и тестовое окружение.
- `@pytest.mark.parametrize` прогоняет одну проверку на нескольких наборах
  входных значений (имя, пароль, оценки, некорректные запросы и права).
- `pytest.raises(ValueError)` проверяет ожидаемую ошибку валидации.
- `tmp_path` изолирует БД и файловое хранилище сессий.
- `client.session_transaction()` проверяет состояние сессии.
- Регрессия: раньше `date.fromisoformat` принимала `20261218`, хотя
  контракт API требует YYYY-MM-DD. Тест сначала воспроизвёл ошибку
  (18 passed, 1 failed), затем формат даты был ограничен проверкой
  исходной строки на совпадение с нормализованной датой. Теперь тест проходит.

Для live coding: добавьте ещё один элемент в список
`@pytest.mark.parametrize` (например, оценку -1) и запустите соответствующий
тест. Можно изменить данные фикстуры и проверить ожидаемый ответ, не трогая
основную БД.

### Отличия от предыдущей версии

Добавлена фабрика приложения; маршруты и схема SQLite сохранены.
Flask-Session по-прежнему хранит сессии на диске, но использует backend
cachelib вместо устаревшего filesystem. Возможно, потребуется повторный
вход после обновления. В интерфейсе ничего не изменено.
`client.py` остался как ручная проверка API на запущенном сервере: он
создаёт запись тестового пользователя в БД работающего приложения,
поэтому для изолированных автоматизированных тестов используйте pytest,
а не этот скрипт.
