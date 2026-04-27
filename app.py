import os
import sqlite3
import time
import json
from flask import Flask, render_template, request, jsonify, session
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = 'super-secret-art-key'

UPLOAD_FOLDER = os.path.join('static', 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def get_db():
    conn = sqlite3.connect('database.db')
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    # Добавлены display_name, role, dob
    conn.execute('''CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        username TEXT UNIQUE NOT NULL,
                        password TEXT NOT NULL,
                        balance INTEGER DEFAULT 0,
                        theme TEXT DEFAULT 'light',
                        display_name TEXT,
                        role TEXT DEFAULT 'Пользователь',
                        dob TEXT
                    )''')
    # Добавлено allowed_reactions
    conn.execute('''CREATE TABLE IF NOT EXISTS posts (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        content TEXT,
                        image_url TEXT,
                        allowed_reactions TEXT DEFAULT 'heart,fire',
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS reactions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        post_id INTEGER NOT NULL,
                        user_id INTEGER NOT NULL,
                        type TEXT NOT NULL,
                        UNIQUE(post_id, user_id)
                    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS comments (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        post_id INTEGER NOT NULL,
                        user_id INTEGER NOT NULL,
                        parent_id INTEGER,
                        content TEXT NOT NULL,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )''')
    conn.commit()
    conn.close()

init_db()

@app.route('/')
def index(): return render_template('index.html')

@app.route('/api/me', methods=['GET', 'PUT'])
def me():
    if 'user_id' not in session: return jsonify(None)
    conn = get_db()
    
    if request.method == 'PUT':
        data = request.json
        conn.execute('''UPDATE users SET display_name=?, role=?, dob=? WHERE id=?''', 
                     (data.get('display_name'), data.get('role'), data.get('dob'), session['user_id']))
        conn.commit()
        return jsonify({"success": True})

    user = conn.execute("SELECT id, username, balance, theme, display_name, role, dob FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    conn.close()
    return jsonify(dict(user)) if user else jsonify(None)

@app.route('/api/register', methods=['POST'])
def register():
    data = request.json
    conn = get_db()
    try:
        hashed_pw = generate_password_hash(data['password'])
        cursor = conn.execute("INSERT INTO users (username, password, display_name) VALUES (?, ?, ?)", 
                              (data['username'], hashed_pw, data['username']))
        conn.commit()
        session['user_id'] = cursor.lastrowid
        session['username'] = data['username']
        return jsonify({"success": True})
    except sqlite3.IntegrityError:
        return jsonify({"error": "Имя занято"}), 400
    finally: conn.close()

@app.route('/api/login', methods=['POST'])
def login():
    data = request.json
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (data['username'],)).fetchone()
    conn.close()
    if user and check_password_hash(user['password'], data['password']):
        session['user_id'] = user['id']
        session['username'] = user['username']
        return jsonify({"success": True})
    return jsonify({"error": "Неверный логин или пароль"}), 401

@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({"success": True})

@app.route('/api/deposit', methods=['POST'])
def deposit():
    if 'user_id' not in session: return jsonify({"error": "Авторизуйтесь"}), 401
    amount = int(request.json.get('amount', 0))
    if amount <= 0: return jsonify({"error": "Сумма должна быть больше 0"}), 400
    conn = get_db()
    conn.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (amount, session['user_id']))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@app.route('/api/support', methods=['POST'])
def support():
    if 'user_id' not in session: return jsonify({"error": "Авторизуйтесь"}), 401
    amount = int(request.json.get('amount', 0))
    if amount <= 0: return jsonify({"error": "Введите корректную сумму"}), 400
    conn = get_db()
    user = conn.execute("SELECT balance FROM users WHERE id = ?", (session['user_id'],)).fetchone()
    if user['balance'] < amount:
        return jsonify({"error": "Недостаточно средств на балансе!"}), 400
    conn.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (amount, session['user_id']))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@app.route('/api/theme', methods=['POST'])
def update_theme():
    if 'user_id' not in session: return jsonify({}), 401
    theme = request.json.get('theme', 'light')
    conn = get_db()
    conn.execute("UPDATE users SET theme = ? WHERE id = ?", (theme, session['user_id']))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@app.route('/api/posts', methods=['GET', 'POST'])
def handle_posts():
    if request.method == 'GET':
        conn = get_db()
        user_id = session.get('user_id', 0)
        posts_raw = conn.execute('''
            SELECT p.*, u.username, u.display_name 
            FROM posts p JOIN users u ON p.user_id = u.id ORDER BY p.created_at DESC
        ''').fetchall()
        
        # Считаем реакции вручную для гибкости
        reactions_raw = conn.execute('SELECT post_id, type, user_id FROM reactions').fetchall()
        conn.close()

        posts =[]
        for p in posts_raw:
            p_dict = dict(p)
            p_dict['reactions'] = {}
            p_dict['my_reaction'] = None
            for r in reactions_raw:
                if r['post_id'] == p['id']:
                    p_dict['reactions'][r['type']] = p_dict['reactions'].get(r['type'], 0) + 1
                    if r['user_id'] == user_id:
                        p_dict['my_reaction'] = r['type']
            posts.append(p_dict)
        return jsonify(posts)
    
    # POST
    if 'user_id' not in session: return jsonify({"error": "Авторизуйтесь"}), 401
    text = request.form.get('text', '')
    allowed_reactions = request.form.get('allowed_reactions', 'heart,fire')
    file = request.files.get('file')
    image_url = None
    if file and file.filename != '':
        filename = f"{int(time.time())}_{secure_filename(file.filename)}"
        file.save(os.path.join(UPLOAD_FOLDER, filename))
        image_url = f"/static/uploads/{filename}"

    conn = get_db()
    conn.execute("INSERT INTO posts (user_id, content, image_url, allowed_reactions) VALUES (?, ?, ?, ?)", 
                 (session['user_id'], text, image_url, allowed_reactions))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@app.route('/api/posts/<int:post_id>/react', methods=['POST'])
def react(post_id):
    if 'user_id' not in session: return jsonify({"error": "Авторизуйтесь"}), 401
    rtype = request.json.get('type')
    conn = get_db()
    # Проверяем, не нажал ли он ту же самую (чтобы убрать)
    existing = conn.execute("SELECT type FROM reactions WHERE post_id=? AND user_id=?", (post_id, session['user_id'])).fetchone()
    if existing and existing['type'] == rtype:
        conn.execute("DELETE FROM reactions WHERE post_id=? AND user_id=?", (post_id, session['user_id']))
    else:
        conn.execute("INSERT OR REPLACE INTO reactions (post_id, user_id, type) VALUES (?, ?, ?)", 
                     (post_id, session['user_id'], rtype))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@app.route('/api/posts/<int:post_id>/comments', methods=['GET', 'POST'])
def comments(post_id):
    conn = get_db()
    if request.method == 'POST':
        if 'user_id' not in session: return jsonify({"error": "Авторизуйтесь"}), 401
        text = request.json.get('content')
        parent_id = request.json.get('parent_id')
        conn.execute("INSERT INTO comments (post_id, user_id, parent_id, content) VALUES (?, ?, ?, ?)", 
                     (post_id, session['user_id'], parent_id, text))
        conn.commit()
        conn.close()
        return jsonify({"success": True})
    
    comms = conn.execute('''
        SELECT c.*, u.display_name, u.username FROM comments c 
        JOIN users u ON c.user_id = u.id 
        WHERE c.post_id = ? ORDER BY c.created_at ASC
    ''', (post_id,)).fetchall()
    conn.close()
    return jsonify([dict(c) for c in comms])

if __name__ == '__main__':
    app.run(debug=True, port=3000)