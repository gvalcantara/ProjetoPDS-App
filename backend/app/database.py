"""SQLite persistence for submissions and analysis results."""
import json
from contextlib import contextmanager
import sqlite3
from pathlib import Path


@contextmanager
def connect(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / 'hattrick.sqlite3', timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version > 3:
        db.close()
        raise RuntimeError('Versão de banco de dados não suportada.')
    if version == 0:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS submissions (id TEXT PRIMARY KEY, metadata TEXT NOT NULL, camera BLOB, result_info TEXT);
        CREATE TABLE IF NOT EXISTS teams (submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE, team INTEGER NOT NULL CHECK(team IN (0,1)), name TEXT, color TEXT, estimated_color TEXT, score INTEGER CHECK(score >= 0), PRIMARY KEY(submission_id, team));
        CREATE TABLE IF NOT EXISTS trajectories (id INTEGER PRIMARY KEY, submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE, track_id INTEGER NOT NULL, team INTEGER, UNIQUE(submission_id, track_id));
        CREATE TABLE IF NOT EXISTS positions (trajectory_id INTEGER NOT NULL REFERENCES trajectories(id) ON DELETE CASCADE, ordinal INTEGER NOT NULL, instant REAL NOT NULL, x REAL NOT NULL, y REAL NOT NULL, PRIMARY KEY(trajectory_id, ordinal));
        CREATE TABLE IF NOT EXISTS ball_actions (submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE, ordinal INTEGER NOT NULL, instant REAL NOT NULL, label TEXT NOT NULL, confidence REAL NOT NULL, PRIMARY KEY(submission_id, ordinal));
        PRAGMA user_version = 1;
        ''')
    if version < 2:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS bounding_boxes (
            submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
            frame_index INTEGER NOT NULL,
            track_id INTEGER NOT NULL,
            instant REAL NOT NULL,
            x1 REAL NOT NULL, y1 REAL NOT NULL, x2 REAL NOT NULL, y2 REAL NOT NULL,
            PRIMARY KEY (submission_id, frame_index, track_id)
        );
        CREATE INDEX IF NOT EXISTS idx_bounding_boxes_track ON bounding_boxes(submission_id, track_id, instant);
        PRAGMA user_version = 2;
        ''')
    if version < 3:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS pending_bounding_boxes (
            submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
            frame_index INTEGER NOT NULL, track_id INTEGER NOT NULL, instant REAL NOT NULL,
            x1 REAL NOT NULL, y1 REAL NOT NULL, x2 REAL NOT NULL, y2 REAL NOT NULL,
            PRIMARY KEY (submission_id, frame_index, track_id)
        );
        PRAGMA user_version = 3;
        ''')
    try:
        with db:
            yield db
    finally:
        db.close()


def save_metadata(folder, metadata):
    camera = folder / 'camera.yaml'
    content = camera.read_bytes() if camera.exists() else None
    with connect(folder.parent) as db:
        db.execute('INSERT INTO submissions(id,metadata,camera) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET metadata=excluded.metadata,camera=COALESCE(excluded.camera,submissions.camera)', (metadata['id'], json.dumps(metadata, ensure_ascii=False), content))
        db.executemany('INSERT OR IGNORE INTO teams(submission_id,team) VALUES(?,?)', [(metadata['id'], 0), (metadata['id'], 1)])


def save_result(folder, metadata, result):
    """Commit complete results and status together; preserve user-edited team data."""
    info = {k: v for k, v in result.items() if k not in ('trajetorias', 'cores_times_rgb')}
    actions = info.get('ball_actions')
    if actions and actions.get('status') == 'completed':
        info['ball_actions'] = {'status': 'completed'}
    with connect(folder.parent) as db:
        db.execute('DELETE FROM bounding_boxes WHERE submission_id=?', (metadata['id'],))
        db.execute('INSERT INTO bounding_boxes SELECT * FROM pending_bounding_boxes WHERE submission_id=?', (metadata['id'],))
        db.execute('DELETE FROM pending_bounding_boxes WHERE submission_id=?', (metadata['id'],))
        db.execute('DELETE FROM trajectories WHERE submission_id=?', (metadata['id'],))
        db.execute('DELETE FROM ball_actions WHERE submission_id=?', (metadata['id'],))
        for trajectory in result.get('trajetorias', []):
            row = db.execute('INSERT INTO trajectories(submission_id,track_id,team) VALUES(?,?,?)', (metadata['id'], trajectory['id_rastreamento'], trajectory.get('time')))
            db.executemany('INSERT INTO positions VALUES(?,?,?,?,?)', ((row.lastrowid, i, p['instante'], p['x'], p['y']) for i, p in enumerate(trajectory['posicoes'])))
        if actions and actions.get('status') == 'completed':
            db.executemany('INSERT INTO ball_actions VALUES(?,?,?,?,?)', ((metadata['id'], i, a['instante'], a['rotulo'], a['confianca']) for i, a in enumerate(actions['events'])))
        for team, rgb in result.get('cores_times_rgb', {}).items():
            color = '#%02x%02x%02x' % tuple(rgb)
            db.execute('UPDATE teams SET estimated_color=?,color=COALESCE(color,?) WHERE submission_id=? AND team=?', (color, color, metadata['id'], int(team)))
        camera = folder / 'camera.yaml'
        db.execute('UPDATE submissions SET metadata=?,result_info=?,camera=COALESCE(?,camera) WHERE id=?', (json.dumps(metadata, ensure_ascii=False), json.dumps(info, ensure_ascii=False), camera.read_bytes() if camera.exists() else None, metadata['id']))


def save_bounding_boxes(root, submission_id, rows):
    if rows:
        with connect(root) as db:
            db.executemany('INSERT INTO pending_bounding_boxes VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                           ((submission_id, *row) for row in rows))


def clear_bounding_boxes(root, submission_id):
    with connect(root) as db:
        db.execute('DELETE FROM pending_bounding_boxes WHERE submission_id=?', (submission_id,))


def claim_reprocessing(root, submission_id):
    with connect(root) as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT metadata, result_info FROM submissions WHERE id=?', (submission_id,)).fetchone()
        if row is None:
            return None
        metadata = json.loads(row['metadata'])
        if metadata['status'] in ('processing', 'received'):
            return False
        metadata['previous_result_available'] = row['result_info'] is not None
        metadata['reprocessing'] = True
        metadata['status'] = 'received'
        for key in ('error', 'progress', 'phase', 'reprocessing_error'):
            metadata.pop(key, None)
        db.execute('UPDATE submissions SET metadata=? WHERE id=?', (json.dumps(metadata, ensure_ascii=False), submission_id))
        return metadata


def get_metadata(root, submission_id):
    with connect(root) as db:
        row = db.execute('SELECT metadata FROM submissions WHERE id=?', (submission_id,)).fetchone()
        return json.loads(row['metadata']) if row else None


def load(root, submission_id):
    with connect(root) as db:
        row = db.execute('SELECT * FROM submissions WHERE id=?', (submission_id,)).fetchone()
        if row is None:
            return None
        metadata = json.loads(row['metadata'])
        result = json.loads(row['result_info']) if row['result_info'] is not None else None
        teams = [dict(r) for r in db.execute('SELECT team,name,color,score FROM teams WHERE submission_id=? ORDER BY team', (submission_id,))]
        estimates = [dict(r) for r in db.execute('SELECT team,estimated_color FROM teams WHERE submission_id=?', (submission_id,))]
        if result is not None:
            if result.get('positions_requested', True):
                result['trajetorias'] = []
                for t in db.execute('SELECT * FROM trajectories WHERE submission_id=? ORDER BY track_id', (submission_id,)):
                    positions = [dict(p) for p in db.execute('SELECT instant AS instante,x,y FROM positions WHERE trajectory_id=? ORDER BY ordinal', (t['id'],))]
                    result['trajetorias'].append({'id_rastreamento': t['track_id'], 'time': t['team'], 'posicoes': positions})
                result['cores_times_rgb'] = {str(t['team']): [int(t['estimated_color'][i:i+2], 16) for i in (1,3,5)] for t in estimates if t['estimated_color']}
                result['bounding_boxes'] = [
                    {'id_rastreamento': box['track_id'], 'instante': box['instant'],
                     'caixa': [box['x1'], box['y1'], box['x2'], box['y2']]}
                    for box in db.execute('SELECT track_id,instant,x1,y1,x2,y2 FROM bounding_boxes WHERE submission_id=? ORDER BY frame_index,track_id', (submission_id,))
                ]
            if result.get('ball_actions', {}).get('status') == 'completed':
                result['ball_actions']['events'] = [dict(a) for a in db.execute('SELECT instant AS instante,label AS rotulo,confidence AS confianca FROM ball_actions WHERE submission_id=? ORDER BY ordinal', (submission_id,))]
        return metadata, result, teams


def update_teams(root, submission_id, teams):
    with connect(root) as db:
        if not db.execute('SELECT 1 FROM submissions WHERE id=?', (submission_id,)).fetchone():
            return False
        db.executemany('UPDATE teams SET name=?,color=?,score=? WHERE submission_id=? AND team=?', [(t.name, t.color, t.score, submission_id, t.team) for t in teams])
        return True


def list_submissions(root):
    """Return compact summaries without loading trajectories or video data."""
    with connect(root) as db:
        records = []
        for row in db.execute('SELECT id, metadata FROM submissions'):
            metadata = json.loads(row['metadata'])
            records.append({
                'id': row['id'],
                'status': metadata['status'],
                'created_at': metadata.get('created_at'),
                'video_filename': metadata.get('video_filename'),
                'reprocessing_error': metadata.get('reprocessing_error'),
            })
        teams = db.execute('SELECT submission_id, team, name, color, score FROM teams ORDER BY team').fetchall()
    by_id = {record['id']: record for record in records}
    for row in teams:
        record = by_id.get(row['submission_id'])
        if record is not None:
            record.setdefault('teams', []).append({key: row[key] for key in ('team', 'name', 'color', 'score')})
    for record in records:
        record.setdefault('teams', [])
    records.sort(key=lambda record: (record['created_at'] is not None, record['created_at'] or '', record['id']), reverse=True)
    return records
