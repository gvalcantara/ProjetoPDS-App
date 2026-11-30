import json

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import main
from hattrick_ai import Posicao, Trajetoria
from types import SimpleNamespace

real_process_submission = main.process_submission


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('HATTRICK_STORAGE', str(tmp_path))
    monkeypatch.setenv('HATTRICK_DEVICE', '0')
    monkeypatch.setattr(main, 'process_submission', lambda folder: None)
    return TestClient(app)


def field_data():
    return {'width': 100, 'height': 80, 'frame_time_seconds': 1.25, 'marks': {
        'top': [[0, 0], [99, 0]], 'bottom': [[0, 79], [99, 79]],
        'left': [[0, 0], [0, 79]], 'right': [[99, 0], [99, 79]]}}


def test_upload_field_and_video(client, tmp_path):
    response = client.post('/api/submissions', data={'calibration_type': 'field', 'field_data': json.dumps(field_data())}, files={'video': ('match.mp4', b'video-data', 'video/mp4')})
    assert response.status_code == 201
    folder = tmp_path / response.json()['id']
    assert (folder / 'video.mp4').read_bytes() == b'video-data'
    metadata = json.loads((folder / 'submission.json').read_text())
    assert metadata['field_data'] == field_data()
    assert metadata['status'] == 'received'


def test_upload_camera(client, tmp_path):
    response = client.post('/api/submissions', data={'calibration_type': 'camera'}, files={'video': ('match.mov', b'video', 'video/quicktime'), 'camera': ('camera.yml', b'camera_model: radial', 'application/yaml')})
    assert response.status_code == 201
    assert (tmp_path / response.json()['id'] / 'camera.yaml').read_bytes() == b'camera_model: radial'


@pytest.mark.parametrize('fps', [15, 30, 60])
def test_accepts_requested_processing_fps(client, tmp_path, fps):
    response = client.post('/api/submissions', data={'calibration_type': 'camera', 'processing_fps': str(fps)}, files={'video': ('match.webm', b'video'), 'camera': ('camera.yaml', b'camera')})
    assert response.status_code == 201
    assert json.loads((tmp_path / response.json()['id'] / 'submission.json').read_text())['processing_fps'] == fps


def test_rejects_out_of_bounds_and_empty_video(client, tmp_path):
    field = field_data()
    field['marks']['top'][1][0] = 100
    response = client.post('/api/submissions', data={'calibration_type': 'field', 'field_data': json.dumps(field)}, files={'video': ('match.mp4', b'video')})
    assert response.status_code == 422
    response = client.post('/api/submissions', data={'calibration_type': 'field', 'field_data': json.dumps(field_data())}, files={'video': ('match.mp4', b'')})
    assert response.status_code == 422
    assert list(tmp_path.iterdir()) == []


def test_rejects_missing_or_conflicting_calibration(client):
    assert client.post('/api/submissions', data={'calibration_type': 'camera'}, files={'video': ('match.mp4', b'video')}).status_code == 422
    assert client.post('/api/submissions', data={'calibration_type': 'camera', 'field_data': '{}'}, files={'video': ('match.mp4', b'video'), 'camera': ('camera.yaml', b'x')}).status_code == 422
    assert client.post('/api/submissions', data={'calibration_type': 'camera', 'processing_fps': '20'}, files={'video': ('match.mp4', b'video'), 'camera': ('camera.yaml', b'x')}).status_code == 422


@pytest.mark.parametrize('kind', ['field', 'camera'])
def test_processes_submission_and_exposes_trajectories(client, tmp_path, monkeypatch, kind):
    monkeypatch.setattr(main, 'process_submission', real_process_submission)
    class Video:
        def __init__(self, path): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def metadados(self): return SimpleNamespace(largura=100, altura=80, total_quadros=2, fps=30)
    class Calibrator:
        def conectar_linhas(self, marks): return marks
        def calibrar(self, marks, dimensions):
            assert dimensions == (100, 80)
            return SimpleNamespace(salvar=lambda path: path.write_text('calibration'))
    class Extractor:
        def __init__(self, camera, dispositivo, confianca):
            assert dispositivo == '0'
            assert confianca == .6
            assert camera.read_text() in ('calibration', 'camera')
            self.cores_times = {0: (230, 20, 30), 1: (20, 40, 220)}
        def processar(self, video, ao_processar_quadro, fps_processamento):
            assert video.read_bytes() == b'video'
            assert fps_processamento == 30
            ao_processar_quadro(0, [], [])
            ao_processar_quadro(.2, [], [])
            return [Trajetoria(7, [Posicao(0.0, .5, -.5)], time=0)]
    monkeypatch.setattr(main, 'LeitorVideo', Video)
    monkeypatch.setattr(main, 'CalibradorCampo', Calibrator)
    monkeypatch.setattr(main, 'ExtratorTrajetorias', Extractor)
    data = {'calibration_type': kind}
    files = {'video': ('match.mp4', b'video')}
    if kind == 'field': data['field_data'] = json.dumps(field_data())
    else: files['camera'] = ('camera.yaml', b'camera')
    response = client.post('/api/submissions', data=data, files=files)
    assert response.status_code == 201
    result = client.get('/api/submissions/' + response.json()['id']).json()
    assert result['status'] == 'completed'
    assert result['progress']['frames_processed'] == 2
    assert result['progress']['total_frames'] == 2
    assert result['progress']['estimated_seconds_remaining'] == 0
    assert result['cores_times_rgb'] == {'0': [230, 20, 30], '1': [20, 40, 220]}
    assert result['trajetorias'] == [{'id_rastreamento': 7, 'posicoes': [{'instante': 0.0, 'x': .5, 'y': -.5}], 'time': 0}]
    assert client.get('/api/submissions/' + response.json()['id'] + '/camera').content == (b'calibration' if kind == 'field' else b'camera')
    if kind == 'field':
        assert result['field_data'] == field_data()


def test_processing_failure_and_unknown_submission(client, monkeypatch):
    monkeypatch.setattr(main, 'process_submission', real_process_submission)
    class Video:
        def __init__(self, path): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def metadados(self): return SimpleNamespace(largura=100, altura=80, total_quadros=0)
    monkeypatch.setattr(main, 'LeitorVideo', Video)
    class Extractor:
        def __init__(self, camera, dispositivo): raise ValueError('invalid calibration')
    monkeypatch.setattr(main, 'ExtratorTrajetorias', Extractor)
    response = client.post('/api/submissions', data={'calibration_type': 'camera'},
                           files={'video': ('match.mp4', b'video'), 'camera': ('camera.yaml', b'bad')})
    result = client.get('/api/submissions/' + response.json()['id']).json()
    assert result['status'] == 'failed'
    assert result['error']
    assert client.get('/api/submissions/invalid').status_code == 404


@pytest.mark.parametrize('bas_fails', [False, True])
def test_optional_ball_actions_preserve_trajectories(client, tmp_path, monkeypatch, bas_fails):
    monkeypatch.setattr(main, 'process_submission', real_process_submission)

    class Video:
        def __init__(self, path): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def metadados(self): return SimpleNamespace(largura=100, altura=80, total_quadros=1, fps=30)

    class Extractor:
        def __init__(self, camera, dispositivo, confianca): self.cores_times = {}
        def processar(self, video, ao_processar_quadro, fps_processamento):
            ao_processar_quadro(0, [], [])
            return [Trajetoria(7, [Posicao(0.0, .5, -.5)])]

    class Detector:
        def __init__(self, dispositivo):
            assert dispositivo == '0'
        def processar(self, video):
            if bas_fails:
                raise RuntimeError('BAS failed')
            from hattrick_ai.ball_actions import AcaoBola
            return [AcaoBola(1.25, 'Pass', .8)]

    monkeypatch.setattr(main, 'LeitorVideo', Video)
    monkeypatch.setattr(main, 'ExtratorTrajetorias', Extractor)
    monkeypatch.setattr(main, 'DetectorAcoesBola', Detector)
    response = client.post('/api/submissions', data={'calibration_type': 'camera', 'detect_ball_actions': 'true'},
                           files={'video': ('match.mp4', b'video'), 'camera': ('camera.yaml', b'camera')})
    result = client.get('/api/submissions/' + response.json()['id']).json()
    assert result['status'] == 'completed'
    assert len(result['trajetorias']) == 1
    if bas_fails:
        assert result['ball_actions']['status'] == 'failed'
        assert 'events' not in result['ball_actions']
    else:
        assert result['ball_actions'] == {'status': 'completed', 'events': [
            {'instante': 1.25, 'rotulo': 'Pass', 'confianca': .8}]}


@pytest.mark.parametrize('bas_fails', [False, True])
@pytest.mark.parametrize('device', [None, 'cpu'])
def test_bas_processing_direct(tmp_path, monkeypatch, bas_fails, device):
    if device is None:
        monkeypatch.delenv('HATTRICK_DEVICE', raising=False)
    else:
        monkeypatch.setenv('HATTRICK_DEVICE', device)
    folder = tmp_path / 'sample'
    folder.mkdir()
    (folder / 'video.mp4').write_bytes(b'video')
    (folder / 'camera.yaml').write_text('camera')
    main.save_metadata(folder, {'id': 'sample', 'status': 'received', 'video_file': 'video.mp4',
                                'calibration_type': 'camera', 'detect_ball_actions': True})

    class Video:
        def __init__(self, path): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def metadados(self): return SimpleNamespace(largura=100, altura=80, total_quadros=1, fps=30)

    class Extractor:
        def __init__(self, camera, dispositivo, confianca):
            assert dispositivo == device
            self.cores_times = {}
        def processar(self, video, ao_processar_quadro, fps_processamento):
            ao_processar_quadro(0, [], [])
            return [Trajetoria(7, [Posicao(0.0, .5, -.5)])]

    class Detector:
        def __init__(self, dispositivo):
            assert dispositivo == device
        def processar(self, video):
            if bas_fails: raise RuntimeError('failure')
            from hattrick_ai.ball_actions import AcaoBola
            return [AcaoBola(1.25, 'Pass', .8)]

    monkeypatch.setattr(main, 'LeitorVideo', Video)
    monkeypatch.setattr(main, 'ExtratorTrajetorias', Extractor)
    monkeypatch.setattr(main, 'DetectorAcoesBola', Detector)
    real_process_submission(folder)
    metadata = json.loads((folder / 'submission.json').read_text())
    result = json.loads((folder / 'trajectories.json').read_text())
    assert metadata['status'] == 'completed'
    assert result['trajetorias'][0]['id_rastreamento'] == 7
    assert result['ball_actions']['status'] == ('failed' if bas_fails else 'completed')
    if not bas_fails:
        assert result['ball_actions']['events'][0] == {'instante': 1.25, 'rotulo': 'Pass', 'confianca': .8}


def test_bas_only_does_not_require_calibration_or_run_positions(client, monkeypatch):
    monkeypatch.setattr(main, 'process_submission', real_process_submission)
    def unexpected(*args, **kwargs):
        raise AssertionError('Não deve inicializar a pipeline de posições')
    class Detector:
        def __init__(self, dispositivo): pass
        def processar(self, video):
            from hattrick_ai.ball_actions import AcaoBola
            return [AcaoBola(1.5, 'Pass', 0.8)]
    monkeypatch.setattr(main, 'LeitorVideo', unexpected)
    monkeypatch.setattr(main, 'ExtratorTrajetorias', unexpected)
    monkeypatch.setattr(main, 'DetectorAcoesBola', Detector)
    response = client.post('/api/submissions', data={'generate_positions': 'false'},
                           files={'video': ('match.mp4', b'video')})
    assert response.status_code == 201
    result = client.get('/api/submissions/' + response.json()['id']).json()
    assert result['status'] == 'completed'
    assert result['positions_requested'] is False
    assert 'trajetorias' not in result
    assert result['ball_actions'] == {'status': 'completed', 'events': [
        {'instante': 1.5, 'rotulo': 'Pass', 'confianca': .8}]}


def test_bas_only_rejects_unused_calibration(client):
    response = client.post('/api/submissions',
                           data={'generate_positions': 'false', 'calibration_type': 'camera'},
                           files={'video': ('match.mp4', b'video'), 'camera': ('camera.yaml', b'camera')})
    assert response.status_code == 422


def test_database_persists_camera_teams_and_results(client, tmp_path, monkeypatch):
    from app import database
    monkeypatch.setattr(main, 'process_submission', real_process_submission)
    class Video:
        def __init__(self, path): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def metadados(self): return SimpleNamespace(largura=100, altura=80, total_quadros=1, fps=30)
    class Extractor:
        def __init__(self, *args, **kwargs): self.cores_times = {0: (10, 20, 30)}
        def processar(self, *args, **kwargs): return [Trajetoria(7, [Posicao(1.0, .2, .3)], time=0)]
    class Detector:
        def __init__(self, *args, **kwargs): pass
        def processar(self, path):
            from hattrick_ai.ball_actions import AcaoBola
            return [AcaoBola(1.25, 'Pass', .8)]
    monkeypatch.setattr(main, 'LeitorVideo', Video)
    monkeypatch.setattr(main, 'ExtratorTrajetorias', Extractor)
    monkeypatch.setattr(main, 'DetectorAcoesBola', Detector)
    response = client.post('/api/submissions', data={'calibration_type': 'camera', 'detect_ball_actions': 'true'}, files={'video': ('match.mp4', b'video'), 'camera': ('camera.yaml', b'camera')})
    identifier = response.json()['id']
    payload = {'teams': [{'team': 0, 'name': 'Azul', 'color': '#123456', 'score': 0}, {'team': 1, 'name': 'Verde', 'color': None, 'score': None}]}
    assert client.put(f'/api/submissions/{identifier}/teams', json=payload).status_code == 200
    (tmp_path / identifier / 'submission.json').unlink()
    (tmp_path / identifier / 'trajectories.json').unlink()
    recovered = client.get(f'/api/submissions/{identifier}').json()
    assert recovered['teams'] == payload['teams']
    assert recovered['trajetorias'][0]['posicoes'][0] == {'instante': 1.0, 'x': .2, 'y': .3}
    assert recovered['cores_times_rgb'] == {'0': [10, 20, 30]}
    assert recovered['ball_actions']['events'][0]['rotulo'] == 'Pass'
    assert client.get(f'/api/submissions/{identifier}/video').content == b'video'
    with database.connect(tmp_path) as db:
        row = db.execute('SELECT camera,metadata FROM submissions WHERE id=?', (identifier,)).fetchone()
        assert row['camera'] == b'camera'
        assert json.loads(row['metadata'])['video_metadata']['width'] == 100
        assert db.execute('SELECT count(*) FROM positions').fetchone()[0] == 1
    payload['teams'][0]['score'] = -1
    assert client.put(f'/api/submissions/{identifier}/teams', json=payload).status_code == 422


def test_legacy_submission_is_imported(client, tmp_path):
    identifier = 'a' * 32
    folder = tmp_path / identifier
    folder.mkdir()
    (folder / 'camera.yaml').write_bytes(b'legacy camera')
    (folder / 'submission.json').write_text(json.dumps({'id': identifier, 'status': 'completed', 'calibration_type': 'camera', 'video_file': 'video.mp4'}))
    (folder / 'trajectories.json').write_text(json.dumps({'positions_requested': True, 'trajetorias': [{'id_rastreamento': 2, 'time': None, 'posicoes': [{'instante': 0, 'x': 1, 'y': 2}]}]}))
    result = client.get(f'/api/submissions/{identifier}').json()
    assert result['trajetorias'][0]['posicoes'][0]['y'] == 2
    (folder / 'submission.json').unlink()
    assert client.get(f'/api/submissions/{identifier}').json()['status'] == 'completed'


def test_list_submissions_returns_compact_summaries(client, tmp_path):
    assert client.get('/api/submissions').json() == []
    older = client.post('/api/submissions', data={'calibration_type': 'camera'}, files={'video': ('old.mp4', b'video'), 'camera': ('camera.yaml', b'camera')}).json()['id']
    newer = client.post('/api/submissions', data={'calibration_type': 'camera'}, files={'video': ('new.mp4', b'video'), 'camera': ('camera.yaml', b'camera')}).json()['id']
    from app import database
    for identifier, timestamp, status in [(older, '2026-01-01T00:00:00+00:00', 'failed'), (newer, '2026-01-02T00:00:00+00:00', 'completed')]:
        metadata, _, _ = database.load(tmp_path, identifier)
        metadata.update(created_at=timestamp, status=status)
        database.save_metadata(tmp_path / identifier, metadata)
    payload = {'teams': [{'team': 0, 'name': 'Azul', 'color': '#123456', 'score': 0}, {'team': 1, 'name': 'Verde', 'color': None, 'score': 2}]}
    assert client.put(f'/api/submissions/{newer}/teams', json=payload).status_code == 200
    response = client.get('/api/submissions')
    assert response.status_code == 200
    matches = response.json()
    assert [match['id'] for match in matches] == [newer, older]
    assert matches[0]['status'] == 'completed'
    assert matches[0]['video_filename'] == 'new.mp4'
    assert matches[0]['teams'] == payload['teams']
    assert matches[1]['status'] == 'failed'
    assert 'trajetorias' not in matches[0]


def test_bounding_boxes_are_saved_and_returned(client, tmp_path, monkeypatch):
    from app import database
    monkeypatch.setattr(main, 'process_submission', real_process_submission)
    class Video:
        def __init__(self, path): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def metadados(self): return SimpleNamespace(largura=100, altura=80, total_quadros=2, fps=30)
    class Extractor:
        def __init__(self, *args, **kwargs): self.cores_times = {}
        def processar(self, video, ao_processar_quadro, fps_processamento):
            track = SimpleNamespace(id=7, deteccao=SimpleNamespace(caixa=(10.5, 11, 20, 30)))
            ao_processar_quadro(0.0, [track], [])
            track.deteccao.caixa = (12, 13, 22, 31)
            ao_processar_quadro(.1, [track], [])
            return [Trajetoria(7, [Posicao(0.0, .5, -.5), Posicao(.1, .6, -.4)])]
    monkeypatch.setattr(main, 'LeitorVideo', Video)
    monkeypatch.setattr(main, 'ExtratorTrajetorias', Extractor)
    response = client.post('/api/submissions', data={'calibration_type': 'camera'}, files={'video': ('match.mp4', b'video'), 'camera': ('camera.yaml', b'camera')})
    identifier = response.json()['id']
    result = client.get(f'/api/submissions/{identifier}').json()
    assert result['bounding_boxes'] == [
        {'id_rastreamento': 7, 'instante': 0.0, 'caixa': [10.5, 11, 20, 30]},
        {'id_rastreamento': 7, 'instante': .1, 'caixa': [12, 13, 22, 31]},
    ]
    with database.connect(tmp_path) as db:
        assert db.execute('SELECT count(*) FROM bounding_boxes').fetchone()[0] == 2
    assert client.get(f'/api/submissions/{identifier}').json()['bounding_boxes'] == result['bounding_boxes']


def test_database_migrates_v1_bounding_boxes(tmp_path):
    import sqlite3
    from app import database
    path = tmp_path / 'hattrick.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE submissions (id TEXT PRIMARY KEY, metadata TEXT NOT NULL, camera BLOB, result_info TEXT)')
        db.execute('PRAGMA user_version = 1')
        db.execute("INSERT INTO submissions(id,metadata) VALUES('old','{}')")
    with database.connect(tmp_path) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 3
        assert db.execute("SELECT id FROM submissions").fetchone()['id'] == 'old'
        assert db.execute('SELECT count(*) FROM bounding_boxes').fetchone()[0] == 0


def test_bounding_boxes_are_cleared_on_processing_failure(tmp_path, monkeypatch):
    from app import database
    folder = tmp_path / 'sample'
    folder.mkdir()
    main.save_metadata(folder, {'id': 'sample', 'status': 'received', 'video_file': 'video.mp4', 'calibration_type': 'camera'})
    class Video:
        def __init__(self, path): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def metadados(self): return SimpleNamespace(largura=100, altura=80, total_quadros=3000, fps=30)
    class Extractor:
        def __init__(self, *args, **kwargs): pass
        def processar(self, video, ao_processar_quadro, fps_processamento):
            track = SimpleNamespace(id=1, deteccao=SimpleNamespace(caixa=(1, 2, 3, 4)))
            for i in range(2000):
                ao_processar_quadro(i / 30, [track], [])
            raise ValueError('failure')
    monkeypatch.setattr(main, 'LeitorVideo', Video)
    monkeypatch.setattr(main, 'ExtratorTrajetorias', Extractor)
    real_process_submission(folder)
    metadata, _, _ = database.load(tmp_path, 'sample')
    assert metadata['status'] == 'failed'
    with database.connect(tmp_path) as db:
        assert db.execute('SELECT count(*) FROM bounding_boxes').fetchone()[0] == 0


def test_reprocess_replaces_results_and_preserves_team_data(client, tmp_path, monkeypatch):
    from app import database
    class Video:
        def __init__(self, path): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def metadados(self): return SimpleNamespace(largura=100, altura=80, total_quadros=1, fps=30)
    class Extractor:
        def __init__(self, camera, **kwargs):
            assert camera.read_text() == 'camera'
            self.cores_times = {0: (10, 20, 30)}
        def processar(self, video, ao_processar_quadro, fps_processamento):
            track = SimpleNamespace(id=4, deteccao=SimpleNamespace(caixa=(2, 3, 4, 5)))
            ao_processar_quadro(0, [track], [])
            return [Trajetoria(4, [Posicao(0, .1, .2)], time=0)]
    monkeypatch.setattr(main, 'LeitorVideo', Video)
    monkeypatch.setattr(main, 'ExtratorTrajetorias', Extractor)
    response = client.post('/api/submissions', data={'calibration_type': 'camera'}, files={'video': ('match.mp4', b'video'), 'camera': ('camera.yaml', b'camera')})
    identifier = response.json()['id']
    folder = tmp_path / identifier
    metadata = database.get_metadata(tmp_path, identifier)
    metadata['status'] = 'completed'
    database.save_result(folder, metadata, {'positions_requested': True, 'trajetorias': [{'id_rastreamento': 9, 'time': None, 'posicoes': []}]})
    teams = {'teams': [{'team': 0, 'name': 'Azul', 'color': '#123456', 'score': 2}, {'team': 1, 'name': 'Verde', 'color': None, 'score': 1}]}
    client.put(f'/api/submissions/{identifier}/teams', json=teams)
    assert client.post(f'/api/submissions/{identifier}/reprocess').status_code == 202
    assert client.post(f'/api/submissions/{identifier}/reprocess').status_code == 409
    (folder / 'submission.json').unlink()
    (folder / 'camera.yaml').unlink()
    real_process_submission(folder)
    result = client.get(f'/api/submissions/{identifier}').json()
    assert result['status'] == 'completed'
    assert result['teams'] == teams['teams']
    assert [t['id_rastreamento'] for t in result['trajetorias']] == [4]
    assert result['bounding_boxes'] == [{'id_rastreamento': 4, 'instante': 0, 'caixa': [2, 3, 4, 5]}]


def test_failed_reprocessing_preserves_previous_results(client, tmp_path, monkeypatch):
    from app import database
    response = client.post('/api/submissions', data={'calibration_type': 'camera'}, files={'video': ('match.mp4', b'video'), 'camera': ('camera.yaml', b'camera')})
    identifier = response.json()['id']
    folder = tmp_path / identifier
    metadata = database.get_metadata(tmp_path, identifier)
    metadata['status'] = 'completed'
    database.save_bounding_boxes(tmp_path, identifier, [(1, 9, 0, 1, 2, 3, 4)])
    database.save_result(folder, metadata, {'positions_requested': True, 'trajetorias': [{'id_rastreamento': 9, 'time': None, 'posicoes': []}]})
    assert client.post(f'/api/submissions/{identifier}/reprocess').status_code == 202
    class BrokenVideo:
        def __init__(self, path): raise ValueError('failure')
    monkeypatch.setattr(main, 'LeitorVideo', BrokenVideo)
    real_process_submission(folder)
    result = client.get(f'/api/submissions/{identifier}').json()
    assert result['status'] == 'completed'
    assert result['reprocessing_error']
    assert result['trajetorias'][0]['id_rastreamento'] == 9
    assert result['bounding_boxes'][0]['caixa'] == [1, 2, 3, 4]
    assert client.get('/api/submissions').json()[0]['reprocessing_error']


def test_reprocess_missing_video_is_rejected(client, tmp_path):
    from app import database
    identifier = client.post('/api/submissions', data={'generate_positions': 'false'}, files={'video': ('match.mp4', b'video')}).json()['id']
    metadata = database.get_metadata(tmp_path, identifier)
    metadata['status'] = 'completed'
    database.save_metadata(tmp_path / identifier, metadata)
    (tmp_path / identifier / metadata['video_file']).unlink()
    assert client.post(f'/api/submissions/{identifier}/reprocess').status_code == 409
    assert database.get_metadata(tmp_path, identifier)['status'] == 'completed'


def test_delete_submission_removes_files_and_related_records(client, tmp_path):
    from app import database
    response = client.post('/api/submissions', data={'calibration_type': 'camera'}, files={'video': ('match.mp4', b'video'), 'camera': ('camera.yaml', b'camera')})
    identifier = response.json()['id']
    folder = tmp_path / identifier
    metadata = database.get_metadata(tmp_path, identifier)
    metadata['status'] = 'completed'
    database.save_bounding_boxes(tmp_path, identifier, [(1, 7, 0, 1, 2, 3, 4)])
    database.save_result(folder, metadata, {'positions_requested': True, 'trajetorias': [{'id_rastreamento': 7, 'time': 0, 'posicoes': [{'instante': 0, 'x': .2, 'y': .3}]}], 'ball_actions': {'status': 'completed', 'events': [{'instante': 0, 'rotulo': 'Pass', 'confianca': .8}]}})
    assert client.delete(f'/api/submissions/{identifier}').json() == {'deleted': True, 'files_removed': True}
    assert not folder.exists()
    assert client.get(f'/api/submissions/{identifier}').status_code == 404
    assert client.get('/api/submissions').json() == []
    with database.connect(tmp_path) as db:
        for table in ('submissions', 'teams', 'trajectories', 'positions', 'ball_actions', 'bounding_boxes', 'pending_bounding_boxes'):
            assert db.execute(f'SELECT count(*) FROM {table}').fetchone()[0] == 0


def test_delete_refuses_processing_and_unknown_submission(client, tmp_path):
    from app import database
    identifier = client.post('/api/submissions', data={'generate_positions': 'false'}, files={'video': ('match.mp4', b'video')}).json()['id']
    assert client.delete(f'/api/submissions/{identifier}').status_code == 409
    assert (tmp_path / identifier / 'video.mp4').exists()
    assert database.get_metadata(tmp_path, identifier)['status'] == 'received'
    assert client.delete('/api/submissions/' + 'a' * 32).status_code == 404
    assert client.delete('/api/submissions/invalid').status_code == 404


def test_chunk_upload_writes_once_and_registers_submission(client, tmp_path):
    payload = {'filename': 'match.mp4', 'size': '10', 'calibration_type': 'camera', 'processing_fps': '15'}
    response = client.post('/api/uploads', data=payload, files={'camera': ('camera.yaml', b'camera')})
    assert response.status_code == 201
    upload_id = response.json()['id']
    assert client.post(f'/api/uploads/{upload_id}/complete').status_code == 409
    assert client.put(f'/api/uploads/{upload_id}?offset=0', content=b'12345').json()['offset'] == 5
    assert client.put(f'/api/uploads/{upload_id}?offset=0', content=b'12345').json()['offset'] == 5
    assert client.put(f'/api/uploads/{upload_id}?offset=0', content=b'other').status_code == 409
    assert client.put(f'/api/uploads/{upload_id}?offset=6', content=b'67890').status_code == 409
    assert client.put(f'/api/uploads/{upload_id}?offset=5', content=b'67890').json()['offset'] == 10
    assert client.post(f'/api/uploads/{upload_id}/complete').status_code == 201
    assert (tmp_path / upload_id / 'video.mp4').read_bytes() == b'1234567890'
    assert (tmp_path / upload_id / 'camera.yaml').read_bytes() == b'camera'
    result = client.get(f'/api/submissions/{upload_id}').json()
    assert result['status'] == 'received'
    assert result['video_filename'] == 'match.mp4'
    assert not (tmp_path / ('.upload-' + upload_id)).exists()


def test_chunk_upload_rejects_overflow_and_can_be_cancelled(client, tmp_path):
    response = client.post('/api/uploads', data={'filename': 'game.webm', 'size': '3', 'generate_positions': 'false'})
    identifier = response.json()['id']
    assert client.put(f'/api/uploads/{identifier}?offset=0', content=b'1234').status_code == 409
    assert client.put(f'/api/uploads/{identifier}?offset=0', content=b'123').status_code == 200
    assert client.delete(f'/api/uploads/{identifier}').status_code == 204
    assert not (tmp_path / ('.upload-' + identifier)).exists()
    assert client.post(f'/api/uploads/{identifier}/complete').status_code == 404
    assert client.post('/api/uploads', data={'filename': 'bad.mp4', 'size': '0', 'generate_positions': 'false'}).status_code == 422


def test_chunk_upload_reports_insufficient_space(client, monkeypatch):
    from collections import namedtuple
    disk = namedtuple('disk', 'total used free')
    monkeypatch.setattr(main.shutil, 'disk_usage', lambda path: disk(100, 99, 1))
    response = client.post('/api/uploads', data={'filename': 'game.mp4', 'size': '10', 'generate_positions': 'false'})
    assert response.status_code == 507
    assert 'Espaço insuficiente' in response.json()['detail']


def test_pending_upload_can_be_discovered_and_verified_before_resume(client, tmp_path):
    response = client.post('/api/uploads', data={'filename': 'match.mp4', 'size': '10', 'generate_positions': 'false'})
    identifier = response.json()['id']
    assert client.put(f'/api/uploads/{identifier}?offset=0', content=b'12345').status_code == 200
    assert client.get('/api/uploads').json() == [{'id': identifier, 'filename': 'match.mp4', 'size': 10, 'offset': 5}]
    assert client.put(f'/api/uploads/{identifier}?offset=0', content=b'wrong').status_code == 409
    assert (tmp_path / ('.upload-' + identifier) / 'video.mp4').read_bytes() == b'12345'
    assert client.put(f'/api/uploads/{identifier}?offset=0', content=b'12345').json()['offset'] == 5
    assert client.put(f'/api/uploads/{identifier}?offset=5', content=b'67890').status_code == 200
    assert client.post(f'/api/uploads/{identifier}/complete').status_code == 201
    assert client.get('/api/uploads').json() == []
