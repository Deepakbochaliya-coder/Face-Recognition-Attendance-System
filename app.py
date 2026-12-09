import hmac
import os
import secrets
import tempfile
from pathlib import Path

import click
from flask import Flask, abort, redirect, render_template, request, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from config import settings, valid_password
from database import SCHEMA, close, db, write
from routes.api import api
from services.demo import seed


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.update(settings())
    app.config.update(overrides or {})
    if app.config['DEMO']:
        demo_dir = tempfile.TemporaryDirectory(prefix='facetrack-demo-')
        app.extensions['demo_dir'] = demo_dir
        app.config['DATA_ROOT'] = Path(demo_dir.name)

    root = app.config['DATA_ROOT']
    for name in ('instance', 'dataset', 'trained_models'):
        (root / name).mkdir(mode=0o700, parents=True, exist_ok=True)
    secret = root / 'instance' / 'secret'
    if not secret.exists():
        with tempfile.NamedTemporaryFile(dir=secret.parent) as temp:
            temp.write(secrets.token_bytes(32))
            temp.flush()
            try:
                os.link(temp.name, secret)
            except FileExistsError:
                pass
    app.secret_key = secret.read_bytes()
    app.teardown_appcontext(close)
    app.register_blueprint(api)
    with app.app_context():
        db().executescript(SCHEMA)
        if app.config['DEMO']:
            seed()

    @app.before_request
    def protect():
        if request.endpoint == 'static':
            return
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            if app.config['DEMO']:
                abort(403, 'The synthetic demo is read-only.')
            token = request.headers.get('X-CSRF-Token') or request.form.get('csrf', '')
            if not token or not hmac.compare_digest(token.encode(), session.get('csrf', '').encode()):
                abort(403, 'Session token expired. Refresh the page.')
        if request.endpoint != 'login' and not (session.get('admin') or app.config['DEMO']):
            if request.path.startswith('/api/'):
                abort(401, 'Please sign in.')
            return redirect('/login')

    @app.after_request
    def headers(response):
        response.headers.update({
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
            'X-Frame-Options': 'DENY',
            'Referrer-Policy': 'same-origin',
            'Permissions-Policy': 'camera=()' if app.config['DEMO'] else 'camera=(self)',
            'Content-Security-Policy': "default-src 'self'; object-src 'none'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:",
        })
        return response

    @app.errorhandler(HTTPException)
    def error(err):
        return {'error': err.description}, err.code

    @app.context_processor
    def context():
        return dict(csrf=session.setdefault('csrf', secrets.token_urlsafe(32)), demo=app.config['DEMO'])

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if app.config['DEMO']:
            return redirect('/')
        message = None
        if request.method == 'POST':
            row = db().execute('SELECT * FROM admins WHERE username=?', (request.form.get('username', ''),)).fetchone()
            if row and check_password_hash(row['password_hash'], request.form.get('password', '')):
                session.clear()
                session.update(admin=row['id'], username=row['username'])
                session.permanent = True
                return redirect('/')
            message = 'Username or password is incorrect.'
        return render_template('login.html', error=message), 401 if message else 200

    @app.post('/logout')
    def logout():
        session.clear()
        return redirect('/login')

    @app.get('/')
    def home():
        return render_template('index.html')

    @app.cli.command('create-admin')
    @click.option('--username', prompt=True)
    @click.password_option()
    def create_admin(username, password):
        username = username.strip()
        if app.config['DEMO'] or not username or not valid_password(password):
            raise click.ClickException('Use local mode, a nonempty username and a password of 5 or more characters starting with a capital letter and including a symbol such as ! or @.')
        with write() as conn:
            if conn.execute('SELECT id FROM admins WHERE username=?', (username,)).fetchone():
                raise click.ClickException('Username already exists.')
            conn.execute('INSERT INTO admins(username,password_hash) VALUES(?,?)', (username, generate_password_hash(password)))
        click.echo('Administrator created.')

    return app


if __name__ == '__main__':
    create_app().run(host='127.0.0.1', port=5050)
