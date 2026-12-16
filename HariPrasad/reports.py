"""Owner-scoped, immutable snapshots of computed report values."""
import json
from flask import abort, g, redirect, render_template, request, url_for
from auth import get_db


def store_report(snapshot):
    db=get_db()
    cursor=db.execute('INSERT INTO reports (user_id, created_at, district, season, snapshot) VALUES (?, ?, ?, ?, ?)',
                     (g.user['id'],snapshot['generated_at'],snapshot['district'],snapshot['season'],
                      json.dumps(snapshot,allow_nan=False)))
    db.commit()
    return cursor.lastrowid


def init_reports(app, group_results):
    with app.app_context():
        db=get_db()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL, district TEXT NOT NULL, season TEXT NOT NULL,
                snapshot TEXT NOT NULL, FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE INDEX IF NOT EXISTS reports_owner ON reports(user_id, id);
        ''')
        db.commit()

    @app.get('/reports')
    def saved_reports():
        if not g.user: return redirect(url_for('login'))
        try: page=max(1,int(request.args.get('page',1)))
        except ValueError: abort(400)
        rows=get_db().execute('SELECT id, created_at, district, season FROM reports WHERE user_id=? ORDER BY id DESC LIMIT 21 OFFSET ?',
                             (g.user['id'],(page-1)*20)).fetchall()
        return render_template('reports.html',reports=rows[:20],page=page,has_next=len(rows)>20)

    @app.get('/reports/<int:report_id>')
    def saved_report(report_id):
        if not g.user: return redirect(url_for('login'))
        row=get_db().execute('SELECT snapshot FROM reports WHERE id=? AND user_id=?',(report_id,g.user['id'])).fetchone()
        if row is None: abort(404)
        snapshot=json.loads(row['snapshot'])
        return render_template('results.html',**snapshot,groups=group_results(snapshot['results']),saved_report=True)
