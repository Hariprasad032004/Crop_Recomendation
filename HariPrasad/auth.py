import os
import re
import secrets
import sqlite3
import time
import hashlib
import click
from datetime import timedelta
from pathlib import Path

from flask import g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


# ---------- Local accounts and session protection ----------
def init_auth(app):
    instance = Path(app.instance_path)
    instance.mkdir(parents=True, exist_ok=True)
    secret_file = instance / 'session.key'
    if not os.environ.get('SECRET_KEY') and not secret_file.exists():
        try:
            with secret_file.open('x') as f:
                f.write(secrets.token_hex(32))
        except FileExistsError:
            pass
    app.config.update(
        SECRET_KEY=os.environ.get('SECRET_KEY') or secret_file.read_text(),
        DATABASE=str(instance / 'accounts.sqlite3'),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE') == '1',
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=32768
    )

    @app.before_request
    def protect_request():
        g.user = None
        if session.get('user_id'):
            g.user = get_db().execute('SELECT id, name, email, auth_version FROM users WHERE id = ?',
                                      (session['user_id'],)).fetchone()
            if g.user and session.get('auth_version',0) != g.user['auth_version']:
                session.clear()
                g.user = None
        if request.endpoint == 'predict' and not g.user:
            return redirect(url_for('login'))
        if request.method == 'POST':
            token = session.get('csrf_token', '')
            if not token or not secrets.compare_digest(token, request.form.get('csrf_token', '')):
                return render_template('message.html', title='Please refresh this page',
                                       message='Your form session expired. Go back and try again.'), 400

    @app.context_processor
    def template_helpers():
        if 'csrf_token' not in session:
            session['csrf_token'] = secrets.token_hex(32)
        return {'csrf_token': session['csrf_token']}

    @app.after_request
    def response_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        if request.endpoint != 'static':
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.teardown_appcontext
    def close_db(error=None):
        db = g.pop('db', None)
        if db is not None:
            db.close()

    @app.route('/register', methods=['GET', 'POST'])
    def register():
        if g.user:
            return redirect(url_for('index'))
        error = None
        if request.method == 'POST':
            if rate_limited():
                return render_template('auth.html', mode='register', error='Too many attempts. Try again in 15 minutes.'), 429
            name = request.form.get('name', '').strip()
            email = request.form.get('email', '').strip().lower()
            password = request.form.get('password', '')
            if not 2 <= len(name) <= 80:
                error = 'Enter a name between 2 and 80 characters.'
            elif len(email) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
                error = 'Enter a valid email address.'
            elif not 10 <= len(password) <= 128:
                error = 'Use a password between 10 and 128 characters.'
            elif password != request.form.get('confirm_password'):
                error = 'The passwords do not match.'
            else:
                try:
                    db = get_db()
                    cursor = db.execute('INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)',
                                        (name, email, generate_password_hash(password)))
                    db.commit()
                    session.clear()
                    session['user_id'] = cursor.lastrowid
                    session['auth_version'] = 0
                    session.permanent = True
                    return redirect(url_for('index'))
                except sqlite3.IntegrityError:
                    error = 'An account already uses this email. Please sign in.'
        return render_template('auth.html', mode='register', error=error), 400 if error else 200

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if g.user:
            return redirect(url_for('index'))
        error = None
        if request.method == 'POST':
            if rate_limited():
                return render_template('auth.html', mode='login', error='Too many attempts. Try again in 15 minutes.'), 429
            email = request.form.get('email', '').strip().lower()
            password = request.form.get('password', '')
            user = get_db().execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
            valid = check_password_hash(user['password_hash'] if user else app.config['DUMMY_PASSWORD_HASH'], password)
            if user and valid and len(password) <= 128:
                session.clear()
                session['user_id'] = user['id']
                session['auth_version'] = user['auth_version']
                session.permanent = True
                return redirect(url_for('index'))
            error = 'Email or password is incorrect.'
        return render_template('auth.html', mode='login', error=error), 401 if error else 200

    @app.post('/logout')
    def logout():
        session.clear()
        return redirect(url_for('index'))

    @app.get('/account-recovery')
    def account_recovery():
        return render_template('message.html',title='Recover your account',
                               message='Ask the local application administrator to verify your identity and issue a password-reset link. Links expire after 15 minutes and work once. Email delivery is not configured.')

    @app.route('/reset-password',methods=['GET','POST'])
    def reset_password():
        error=None
        if request.method=='POST':
            if rate_limited():
                return render_template('reset_password.html',error='Too many attempts. Try again in 15 minutes.'),429
            token=request.form.get('reset_token','')
            password=request.form.get('password','')
            if not 10<=len(password)<=128 or password!=request.form.get('confirm_password'):
                error='Use matching passwords between 10 and 128 characters.'
            elif not 32<=len(token)<=128:
                error='This reset link is invalid or has expired.'
            else:
                digest=hashlib.sha256(token.encode()).hexdigest()
                password_hash=generate_password_hash(password)
                db=get_db()
                # Lock before token lookup so concurrent submissions cannot reuse it.
                db.execute('BEGIN IMMEDIATE')
                reset=db.execute('SELECT user_id FROM password_resets WHERE token_hash=? AND expires_at>?',
                                 (digest,time.time())).fetchone()
                if reset:
                    db.execute('UPDATE users SET password_hash=?, auth_version=auth_version+1 WHERE id=?',
                               (password_hash,reset['user_id']))
                    db.execute('DELETE FROM password_resets WHERE user_id=?',(reset['user_id'],))
                    db.commit()
                    session.clear()
                    return render_template('message.html',title='Password changed',message='Your password has been updated and existing sessions revoked. Sign in with your new password.')
                db.rollback()
                error='This reset link is invalid or has expired.'
        return render_template('reset_password.html',error=error),400 if error else 200

    @app.cli.command('issue-reset')
    @click.argument('email')
    def issue_reset(email):
        """Administrator only: verify ownership before sharing this single-use link."""
        db=get_db()
        user=db.execute('SELECT id FROM users WHERE email=?',(email.strip().lower(),)).fetchone()
        if not user: raise click.ClickException('No matching local account.')
        token=secrets.token_urlsafe(32)
        db.execute('DELETE FROM password_resets WHERE user_id=? OR expires_at<=?',(user['id'],time.time()))
        db.execute('INSERT INTO password_resets (user_id,token_hash,expires_at) VALUES (?,?,?)',
                   (user['id'],hashlib.sha256(token.encode()).hexdigest(),time.time()+900))
        db.commit()
        base=os.environ.get('PUBLIC_BASE_URL','http://127.0.0.1:5000').rstrip('/')
        click.echo(base+'/reset-password#'+token)

    app.config['DUMMY_PASSWORD_HASH'] = generate_password_hash(secrets.token_hex(24))
    with app.app_context():
        db = get_db()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
                auth_version INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS auth_attempts (address TEXT NOT NULL, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS password_resets (
                user_id INTEGER NOT NULL, token_hash TEXT NOT NULL UNIQUE, expires_at REAL NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );
        ''')
        if 'auth_version' not in {row['name'] for row in db.execute('PRAGMA table_info(users)')}:
            db.execute('ALTER TABLE users ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 0')
        db.commit()


def get_db():
    from flask import current_app
    if 'db' not in g:
        g.db = sqlite3.connect(current_app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
    return g.db


def rate_limited():
    db = get_db()
    now = time.time()
    address = request.remote_addr or 'local'
    db.execute('DELETE FROM auth_attempts WHERE created < ?', (now - 900,))
    count = db.execute('SELECT COUNT(*) FROM auth_attempts WHERE address = ?', (address,)).fetchone()[0]
    db.execute('INSERT INTO auth_attempts VALUES (?, ?)', (address, now))
    db.commit()
    return count >= 15
