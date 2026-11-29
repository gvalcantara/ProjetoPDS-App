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
