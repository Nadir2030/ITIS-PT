import os
import sqlite3
import secrets
from datetime import date
from functools import wraps
from flask import Flask, current_app, g, session, request, render_template, redirect, url_for, abort, jsonify
from flask_session import Session
from cachelib.file import FileSystemCache
from werkzeug.security import generate_password_hash, check_password_hash

SUBJECTS = ['История', 'Обществознание', 'Английский язык', 'Программирование', 'Информатика']

def db():
    if 'db' not in g:
        g.db = sqlite3.connect(current_app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
        # SQLite LIKE без дополнительной обработки нечувствителен к регистру только для ASCII.
        g.db.create_function('CASEFOLD', 1, lambda value: str(value or '').casefold())
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db

def close_db(error):
    connection = g.pop('db', None)
    if connection is not None:
        connection.close()

def init_db():
    db().executescript('''
    CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS subjects (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), name TEXT NOT NULL, UNIQUE(user_id,name));
    CREATE TABLE IF NOT EXISTS grades (id INTEGER PRIMARY KEY, subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE, value INTEGER NOT NULL CHECK(value BETWEEN 1 AND 5), date TEXT NOT NULL, comment TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), text TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS likes (note_id INTEGER REFERENCES notes(id) ON DELETE CASCADE, user_id INTEGER REFERENCES users(id), PRIMARY KEY(note_id,user_id));
    ''')
    db().commit()

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get('user_id'):
            if request.path.startswith('/api/'):
                return jsonify(error='Требуется вход'), 401
            return redirect(url_for('login'))
        return fn(*args, **kwargs)
    return wrapper

def subjects():
    return db().execute('SELECT * FROM subjects WHERE user_id=? ORDER BY name', (session['user_id'],)).fetchall()

# Общая часть SQL-запроса. Владелец всегда определяется по сессии.
GRADE_FROM = (
    " FROM grades JOIN subjects ON grades.subject_id=subjects.id"
    " WHERE subjects.user_id=?"
)
GRADE_SELECT = "SELECT grades.*, subjects.name AS subject" + GRADE_FROM
SORT_COLUMNS = {
    'date': 'grades.date', 'value': 'grades.value',
    'subject': 'CASEFOLD(subjects.name)', 'id': 'grades.id',
}


def grade_rows(subject_id=None):
    sql = GRADE_SELECT
    params = [session['user_id']]
    if subject_id is not None:
        sql += " AND grades.subject_id=?"
        params.append(subject_id)
    return db().execute(sql + " ORDER BY grades.date DESC, grades.id DESC", params).fetchall()


def own_grade(id):
    # Не загружаем все оценки: проверка владельца и ID происходит в SQLite.
    row = db().execute(GRADE_SELECT + " AND grades.id=?", (session['user_id'], str(id))).fetchone()
    return dict(row) if row is not None else None


def valid_username(username):
    return bool(username.strip())


def valid_password(password):
    return len(password) >= 6


def parse_grade(data):
    try:
        sid = int(str(data.get('subject_id','')))
        value = int(str(data.get('value','')))
        raw_day = str(data.get('date', ''))
        day = date.fromisoformat(raw_day).isoformat()
        if raw_day != day:
            raise ValueError('Ожидается YYYY-MM-DD')
    except (ValueError, TypeError):
        raise ValueError('Укажите предмет, оценку и корректную дату')
    if value not in range(1, 6):
        raise ValueError('Оценка должна быть от 1 до 5, предмет — из вашего списка')
    return sid, value, day, str(data.get('comment','')).strip()


def validate_grade(data):
    values = parse_grade(data)
    if values[0] not in [s['id'] for s in subjects()]:
        raise ValueError('Оценка должна быть от 1 до 5, предмет — из вашего списка')
    return values

def filtered():
    """Поиск, фильтрация, сортировка и пагинация выполняются средствами SQLite."""
    where = GRADE_FROM
    params = [session['user_id']]

    subject_id = request.args.get('subject_id', '').strip()
    if subject_id:
        where += " AND grades.subject_id=?"
        params.append(subject_id)

    value = request.args.get('value', '').strip()
    if value:
        where += " AND grades.value=?"
        params.append(value)

    query = request.args.get('q', '').strip()
    if query:
        # Ищем буквальное вхождение текста (включая % и _), без SQL-инъекций.
        pattern = '%' + query.casefold().replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
        where += " AND (CASEFOLD(subjects.name) LIKE ? ESCAPE '!' OR CASEFOLD(grades.comment) LIKE ? ESCAPE '!')"
        params.extend([pattern, pattern])

    sort_column = SORT_COLUMNS.get(request.args.get('sort', 'date'), SORT_COLUMNS['date'])
    direction = 'ASC' if request.args.get('order', 'desc') == 'asc' else 'DESC'
    page = max(1, request.args.get('page', 1, type=int))
    limit = min(100, max(1, request.args.get('limit', 10, type=int)))
    count = db().execute("SELECT COUNT(*)" + where, params).fetchone()[0]
    pages = (count + limit - 1) // limit

    if page > pages:
        return [], page, pages

    # Имя столбца и направление берутся только из белого списка, остальные значения — параметры.
    sql = (
        "SELECT grades.*, subjects.name AS subject" + where
        + f" ORDER BY {sort_column} {direction}, grades.id {direction} LIMIT ? OFFSET ?"
    )
    rows = db().execute(sql, [*params, limit, (page - 1) * limit]).fetchall()
    return rows, page, pages


def register():
    error = None
    if request.method=='POST':
        name=request.form.get('username','').strip()
        password=request.form.get('password','')
        if not valid_username(name) or not valid_password(password):
            error='Введите имя и пароль от 6 символов'
        else:
            try:
                cursor=db().execute('INSERT INTO users(username,password_hash) VALUES (?,?)',(name,generate_password_hash(password)))
                db().executemany('INSERT INTO subjects(user_id,name) VALUES (?,?)',[(cursor.lastrowid,s) for s in SUBJECTS])
                db().commit()
                return redirect(url_for('login'))
            except sqlite3.IntegrityError:
                db().rollback()
                error='Имя уже занято'
    return render_template('auth.html', title='Регистрация', error=error)

def login():
    error=None
    if request.method=='POST':
        user=db().execute('SELECT * FROM users WHERE username=?',(request.form.get('username','').strip(),)).fetchone()
        if user and check_password_hash(user['password_hash'],request.form.get('password','')):
            session.clear()
            session['user_id']=user['id']
            session['username']=user['username']
            current_app.session_interface.regenerate(session)
            return redirect(url_for('index'))
        error='Неверное имя или пароль'
    return render_template('auth.html',title='Вход',error=error)

def logout():
    session.clear()
    return redirect(url_for('index'))

def index():
    rows=grade_rows() if session.get('user_id') else []
    return render_template('index.html', subjects=subjects() if session.get('user_id') else [], rows=rows)

@login_required
def subject_list():
    error=None
    if request.method=='POST':
        name=request.form.get('name','').strip()
        if not name: error='Введите название'
        else:
            try:
                db().execute('INSERT INTO subjects(user_id,name) VALUES (?,?)',(session['user_id'],name)); db().commit()
                return redirect(url_for('subject_list'))
            except sqlite3.IntegrityError:
                db().rollback(); error='Предмет уже существует'
    return render_template('subjects.html',subjects=subjects(),error=error)

@login_required
def subject_detail(id):
    subject=next((s for s in subjects() if s['id']==id),None)
    if subject is None: abort(404)
    return render_template('detail.html',subject=subject,rows=grade_rows(subject_id=id))

@login_required
def grades():
    rows,page,pages=filtered()
    return render_template('grades.html',rows=rows,page=page,pages=pages,subjects=subjects())

@login_required
def grade_form(id=None):
    item=own_grade(id) if id is not None else {'date':date.today().isoformat()}
    if item is None: abort(404)
    error=None
    if request.method=='POST':
        item=request.form.to_dict()
        try:
            values=validate_grade(item)
            if id is None: db().execute('INSERT INTO grades(subject_id,value,date,comment) VALUES (?,?,?,?)',values)
            else: db().execute('UPDATE grades SET subject_id=?,value=?,date=?,comment=? WHERE id=?',(*values,id))
            db().commit()
            return redirect(url_for('grades'))
        except ValueError as e: error=str(e)
    return render_template('grade_form.html',item=item,subjects=subjects(),error=error,id=id)

@login_required
def grade_delete(id):
    if not own_grade(id): abort(404)
    db().execute('DELETE FROM grades WHERE id=?',(id,)); db().commit()
    return redirect(url_for('grades'))

@login_required
def statistics():
    rows=db().execute('SELECT subjects.name, COUNT(grades.id) AS count, ROUND(AVG(grades.value),2) AS average FROM subjects LEFT JOIN grades ON grades.subject_id=subjects.id WHERE subjects.user_id=? GROUP BY subjects.id',(session['user_id'],)).fetchall()
    return render_template('statistics.html',rows=rows)

@login_required
def guestbook():
    error=None
    if request.method=='POST':
        message=request.form.get('text','').strip()
        if not message: error='Введите текст'
        else:
            db().execute('INSERT INTO notes(user_id,text) VALUES (?,?)',(session['user_id'],message)); db().commit()
            return redirect(url_for('guestbook'))
    rows=db().execute('SELECT notes.*, users.username, COUNT(likes.user_id) AS likes FROM notes JOIN users ON notes.user_id=users.id LEFT JOIN likes ON notes.id=likes.note_id GROUP BY notes.id ORDER BY notes.id DESC').fetchall()
    return render_template('guestbook.html',rows=rows,error=error)

@login_required
def like(id):
    if not db().execute('SELECT id FROM notes WHERE id=?',(id,)).fetchone(): abort(404)
    db().execute('INSERT OR IGNORE INTO likes(note_id,user_id) VALUES (?,?)',(id,session['user_id'])); db().commit()
    return redirect(url_for('guestbook'))

@login_required
def note_delete(id):
    # Гостевая книга общая, поэтому существование записи не является секретом.
    note = db().execute('SELECT user_id FROM notes WHERE id=?', (str(id),)).fetchone()
    if note is None:
        abort(404)
    if note['user_id'] != session['user_id']:
        abort(403)
    db().execute('DELETE FROM notes WHERE id=? AND user_id=?',(id,session['user_id'])); db().commit()
    return redirect(url_for('guestbook'))

@login_required
def api_grades(id=None):
    item=own_grade(id) if id is not None else None
    if id is not None and item is None: return jsonify(error='Запись не найдена'),404
    if request.method=='GET':
        if id is not None: return jsonify(item)
        rows,page,pages=filtered()
        return jsonify(items=[dict(r) for r in rows],page=page,pages=pages)
    if request.method=='DELETE':
        db().execute('DELETE FROM grades WHERE id=?',(id,)); db().commit()
        return jsonify(message='Удалено')
    data=request.get_json(silent=True)
    if not isinstance(data,dict): return jsonify(error='Ожидается JSON-объект'),400
    if request.method=='PATCH': data={**item,**data}
    try: values=validate_grade(data)
    except ValueError as e: return jsonify(error=str(e)),400
    if id is None:
        id=db().execute('INSERT INTO grades(subject_id,value,date,comment) VALUES (?,?,?,?)',values).lastrowid
        status=201
    else:
        db().execute('UPDATE grades SET subject_id=?,value=?,date=?,comment=? WHERE id=?',(*values,id)); status=200
    db().commit()
    return jsonify(own_grade(id)),status

@login_required
def api_subjects():
    return jsonify([dict(s) for s in subjects()])

def access_error(error):
    # Личные ресурсы другого пользователя отвечают 404, чтобы не раскрывать их существование.
    message = 'Доступ запрещён' if error.code == 403 else 'Запись не найдена'
    if request.path.startswith('/api/'):
        return jsonify(error=message), error.code
    return render_template('error.html', status=error.code, message=message), error.code


def create_app(test_config=None, *, instance_path=None):
    # Flask создаёт отдельный экземпляр приложения для каждого теста.
    options = {'instance_path': str(instance_path)} if instance_path is not None else {}
    app = Flask(__name__, **options)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get('SECRET_KEY') or secrets.token_hex(32),
        DATABASE=os.path.join(app.instance_path, 'gradebook.db'),
        SESSION_TYPE='cachelib',
        SESSION_FILE_DIR=os.path.join(app.instance_path, 'sessions'),
        SESSION_PERMANENT=False,
    )
    if test_config is not None:
        app.config.update(test_config)

    # Настройки применены ДО создания БД и каталога сессий.
    os.makedirs(app.instance_path, exist_ok=True)
    if app.config['SESSION_TYPE'] == 'cachelib' and not app.config.get('SESSION_CACHELIB'):
        app.config['SESSION_CACHELIB'] = FileSystemCache(
            cache_dir=app.config['SESSION_FILE_DIR']
        )
    Session(app)
    app.teardown_appcontext(close_db)
    app.register_error_handler(403, access_error)
    app.register_error_handler(404, access_error)

    app.add_url_rule('/register', view_func=register, methods=['GET','POST'])
    app.add_url_rule('/login', view_func=login, methods=['GET','POST'])
    app.add_url_rule('/logout', view_func=logout, methods=['POST'])
    app.add_url_rule('/', view_func=index, methods=['GET'])
    app.add_url_rule('/subjects', view_func=subject_list, methods=['GET','POST'])
    app.add_url_rule('/subjects/<int:id>', view_func=subject_detail, methods=['GET'])
    app.add_url_rule('/grades', view_func=grades, methods=['GET'])
    app.add_url_rule('/grades/add', view_func=grade_form, methods=['GET','POST'])
    app.add_url_rule('/grades/<int:id>/edit', view_func=grade_form, methods=['GET','POST'])
    app.add_url_rule('/grades/<int:id>/delete', view_func=grade_delete, methods=['POST'])
    app.add_url_rule('/statistics', view_func=statistics, methods=['GET'])
    app.add_url_rule('/guestbook', view_func=guestbook, methods=['GET','POST'])
    app.add_url_rule('/guestbook/<int:id>/like', view_func=like, methods=['POST'])
    app.add_url_rule('/guestbook/<int:id>/delete', view_func=note_delete, methods=['POST'])
    app.add_url_rule('/api/grades', view_func=api_grades, methods=['GET','POST'])
    app.add_url_rule('/api/grades/<int:id>', view_func=api_grades, methods=['GET','PUT','PATCH','DELETE'])
    app.add_url_rule('/api/subjects', view_func=api_subjects, methods=['GET'])

    with app.app_context():
        init_db()
    return app


if __name__ == '__main__':
    create_app().run()
