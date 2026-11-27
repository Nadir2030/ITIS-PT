import os, sqlite3, secrets
from pathlib import Path
from flask import Flask, request, jsonify, g, session, redirect, url_for, render_template, abort
from flask_session import Session
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
base = Path(__file__).resolve().parent
app.config.update(SECRET_KEY=os.environ.get('SECRET_KEY') or secrets.token_hex(32), SESSION_TYPE='filesystem', SESSION_FILE_DIR=str(base/'flask_session'), SESSION_PERMANENT=False, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax')
Session(app)

def db():
    if 'db' not in g:
        g.db = sqlite3.connect(base/'notes.db')
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys=ON')
    return g.db

@app.teardown_appcontext
def close_db(error):
    conn = g.pop('db', None)
    if conn is not None: conn.close()

with app.app_context():
    db().executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY AUTOINCREMENT, author TEXT NOT NULL, text TEXT NOT NULL, likes INTEGER NOT NULL DEFAULT 0 CHECK(likes>=0), user_id INTEGER NOT NULL REFERENCES users(id));''')

@app.before_request
def protect():
    if request.endpoint == 'static': return
    if request.method not in ('GET','HEAD','OPTIONS'):
        token = request.headers.get('X-CSRF-Token') or request.form.get('csrf')
        if not token or token != session.get('csrf'): abort(400, 'Invalid CSRF token')
    if request.endpoint not in ('login','register') and not session.get('user_id'):
        if request.path.startswith(('/notes','/authors')): return jsonify(error='Login required'),401
        return redirect(url_for('login'))

@app.context_processor
def csrf_context():
    return {'csrf': session.setdefault('csrf', secrets.token_hex(24))}

@app.route('/register', methods=['GET','POST'])
@app.route('/login', methods=['GET','POST'])
def login():
    register = request.path == '/register'
    error = None
    if request.method == 'POST':
        name = request.form.get('username','').strip(); password = request.form.get('password','')
        if not name or len(name)>80 or len(password)<8 or len(password)>256: error='Имя до 80 символов, пароль от 8 до 256 символов.'
        elif register:
            try:
                db().execute('INSERT INTO users(username,password_hash) VALUES (?,?)',(name,generate_password_hash(password))); db().commit()
                return redirect(url_for('login'))
            except sqlite3.IntegrityError:
                db().rollback(); error='Имя уже занято'
        else:
            user=db().execute('SELECT * FROM users WHERE username=?',(name,)).fetchone()
            if user and check_password_hash(user['password_hash'],password):
                session.clear(); session['user_id']=user['id']; session['csrf']=secrets.token_hex(24); app.session_interface.regenerate(session)
                return redirect(url_for('index'))
            error='Неверное имя или пароль'
    return render_template('auth.html',register=register,error=error)

@app.post('/logout')
def logout():
    session.clear(); return redirect(url_for('login'))

SELECT='SELECT n.id,n.author,n.text,n.likes,u.username AS owner FROM notes n JOIN users u ON n.user_id=u.id WHERE n.user_id=?'
def find_note(note_id):
    return db().execute(SELECT+' AND n.id=?',(session['user_id'],note_id)).fetchone()
def valid_text(v): return isinstance(v,str) and bool(v.strip())
def body():
    data=request.get_json(silent=True) if request.is_json else request.form.to_dict()
    return data if isinstance(data,dict) else {}
def missing(): return jsonify(error='Note not found'),404

@app.get('/')
def index():
    return render_template('index.html',notes=db().execute(SELECT+' ORDER BY n.id',(session['user_id'],)).fetchall())

@app.route('/notes',methods=['GET','POST','DELETE'])
def notes():
    uid=session['user_id']
    if request.method=='POST':
        data=body()
        if not all(valid_text(data.get(k)) for k in ('author','text')): return jsonify(error='author and text are required'),400
        cur=db().execute('INSERT INTO notes(author,text,user_id) VALUES (?,?,?)',(data['author'],data['text'],uid)); db().commit()
        return jsonify(dict(find_note(cur.lastrowid))),201
    author=request.args.get('author')
    if request.method=='DELETE':
        if not valid_text(author): return jsonify(error='author is required'),400
        cur=db().execute('DELETE FROM notes WHERE user_id=? AND author=?',(uid,author)); db().commit(); return jsonify(deleted=cur.rowcount)
    try: limit=int(request.args.get('limit',10)); offset=int(request.args.get('offset',0))
    except ValueError: return jsonify(error='Invalid limit or offset'),400
    sort=request.args.get('sort','id'); order=request.args.get('order','asc')
    if not 1<=limit<=100 or not 0<=offset<=9223372036854775807 or sort not in ('id','likes') or order not in ('asc','desc'): return jsonify(error='Invalid query parameters'),400
    sql=SELECT; args=[uid]
    if author is not None: sql+=' AND n.author=?'; args.append(author)
    sql+=f' ORDER BY n.{sort} {order} LIMIT ? OFFSET ?'; args.extend([limit,offset])
    return jsonify([dict(n) for n in db().execute(sql,args)])

@app.route('/notes/<int:note_id>',methods=['GET','PUT','PATCH','DELETE'])
def note(note_id):
    if note_id>9223372036854775807: return missing()
    row=find_note(note_id)
    if row is None: return missing()
    if request.method=='GET': return jsonify(dict(row))
    uid=session['user_id']
    if request.method=='DELETE':
        db().execute('DELETE FROM notes WHERE id=? AND user_id=?',(note_id,uid)); db().commit(); return jsonify(deleted=note_id)
    data=body(); fields=[k for k in ('author','text') if k in data]
    if not fields or (request.method=='PUT' and len(fields)!=2) or not all(valid_text(data[k]) for k in fields): return jsonify(error='Invalid fields'),400
    db().execute('UPDATE notes SET '+','.join(k+'=?' for k in fields)+' WHERE id=? AND user_id=?',[data[k] for k in fields]+[note_id,uid]); db().commit()
    return jsonify(dict(find_note(note_id)))

@app.post('/notes/<int:note_id>/like')
def like(note_id):
    if note_id>9223372036854775807 or not find_note(note_id): return missing()
    db().execute('UPDATE notes SET likes=likes+1 WHERE id=? AND user_id=?',(note_id,session['user_id'])); db().commit(); return jsonify(dict(find_note(note_id)))

@app.get('/authors')
def authors():
    return jsonify([dict(r) for r in db().execute('SELECT author,COUNT(*) AS notes,SUM(likes) AS likes FROM notes WHERE user_id=? GROUP BY author ORDER BY author',(session['user_id'],))])

@app.errorhandler(sqlite3.Error)
def database_error(error):
    db().rollback(); return jsonify(error='Database error'),500

if __name__=='__main__': app.run(port=5000)
