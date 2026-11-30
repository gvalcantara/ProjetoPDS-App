import json
import os
import shutil
import logging
import math
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi.responses import FileResponse
from . import database

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, model_validator
from hattrick_ai import CalibradorCampo, ExtratorTrajetorias, LeitorVideo
from hattrick_ai.ball_actions import DetectorAcoesBola


class FieldMarks(BaseModel):
    model_config = ConfigDict(extra="forbid")
    top: list[tuple[StrictInt, StrictInt]] = Field(min_length=2)
    bottom: list[tuple[StrictInt, StrictInt]] = Field(min_length=2)
    left: list[tuple[StrictInt, StrictInt]] = Field(min_length=2)
    right: list[tuple[StrictInt, StrictInt]] = Field(min_length=2)
    center: list[tuple[StrictInt, StrictInt]] | None = Field(default=None, min_length=2)
    center_spot: tuple[StrictInt, StrictInt] | None = None

    @model_validator(mode="after")
    def validate_center(self):
        if self.center_spot is not None and self.center is None:
            raise ValueError("O ponto central requer a linha central.")
        return self


class FieldData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    frame_time_seconds: float = Field(ge=0, allow_inf_nan=False)
    marks: FieldMarks

    @model_validator(mode="after")
    def validate_bounds(self):
        for key, value in self.marks.model_dump(exclude_none=True).items():
            points = [value] if key == "center_spot" else value
            if any(not (0 <= x < self.width and 0 <= y < self.height) for x, y in points):
                raise ValueError(f"Pontos de {key} fora dos limites do quadro.")
        return self


app = FastAPI(title="Hattrick API", version="0.1.0")
logger = logging.getLogger(__name__)


def storage_root() -> Path:
    return Path(os.environ.get("HATTRICK_STORAGE", Path(__file__).resolve().parents[2] / "storage"))


@app.get("/api/health")
def health():
    return {"status": "ok"}


def save_metadata(folder: Path, metadata: dict):
    database.save_metadata(folder, metadata)
    temporary = folder / "submission.json.tmp"
    temporary.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(folder / "submission.json")


def process_submission(folder: Path):
    metadata = database.get_metadata(folder.parent, folder.name)
    if metadata is None:
        metadata = json.loads((folder / "submission.json").read_text(encoding="utf-8"))
    reprocessing = metadata.get("reprocessing", False)
    previous_result_available = metadata.get("previous_result_available", False)
    try:
        metadata["status"] = "processing"
        save_metadata(folder, metadata)
        video_path = folder / metadata["video_file"]
        dispositivo = os.environ.get("HATTRICK_DEVICE") or None
        positions_requested = metadata.get("generate_positions", True)
        result = {"positions_requested": positions_requested}
        if positions_requested:
            database.clear_bounding_boxes(folder.parent, metadata['id'])
            caixas_pendentes = []
            camera_path = folder / "camera.yaml"
            if reprocessing:
                with database.connect(folder.parent) as db:
                    camera_row = db.execute('SELECT camera FROM submissions WHERE id=?', (metadata['id'],)).fetchone()
                if camera_row and camera_row['camera']:
                    camera_path.write_bytes(camera_row['camera'])
            with LeitorVideo(video_path) as video:
                info = video.metadados()
            metadata["video_metadata"] = {"width": info.largura, "height": info.altura, "fps": info.fps, "total_frames": info.total_quadros}
            if metadata["calibration_type"] == "field" and not (reprocessing and camera_path.is_file()):
                field = metadata["field_data"]
                if (field["width"], field["height"]) != (info.largura, info.altura):
                    raise ValueError("A resolução das marcações não corresponde à do vídeo.")
                calibrador = CalibradorCampo()
                marks = calibrador.conectar_linhas(field["marks"])
                calibrador.calibrar(marks, (info.largura, info.altura)).salvar(camera_path)
                metadata["camera_file"] = "camera.yaml"
            extrator = ExtratorTrajetorias(camera_path, dispositivo=dispositivo, confianca=0.6)
            inicio = time.monotonic()
            ultima_atualizacao = inicio
            quadros = 0
            fps_processamento = metadata.get("processing_fps", 30)
            fps_efetivo = min(fps_processamento, info.fps)
            total = math.floor((info.total_quadros - 1) * fps_efetivo / info.fps + 1e-9) + 1 if info.total_quadros > 0 else None
            metadata["progress"] = {"frames_processed": 0, "total_frames": total,
                                    "fps": None, "estimated_seconds_remaining": None}
            save_metadata(folder, metadata)

            def atualizar_progresso(instante, rastreamentos, posicoes):
                nonlocal quadros, ultima_atualizacao
                quadros += 1
                for rastreamento in rastreamentos:
                    x1, y1, x2, y2 = rastreamento.deteccao.caixa
                    caixas_pendentes.append((quadros, int(rastreamento.id), float(instante),
                                             float(x1), float(y1), float(x2), float(y2)))
                if len(caixas_pendentes) >= 2000:
                    database.save_bounding_boxes(folder.parent, metadata['id'], caixas_pendentes)
                    caixas_pendentes.clear()
                agora = time.monotonic()
                if agora - ultima_atualizacao < 2 and quadros != total:
                    return
                decorrido = agora - inicio
                fps = quadros / decorrido if decorrido > 0 else None
                restante = max(0, total - quadros) / fps if total and fps else None
                metadata["progress"] = {"frames_processed": quadros, "total_frames": total,
                                        "fps": fps, "estimated_seconds_remaining": restante}
                save_metadata(folder, metadata)
                ultima_atualizacao = agora

            trajetorias = extrator.processar(video_path, ao_processar_quadro=atualizar_progresso,
                                             fps_processamento=fps_processamento)
            database.save_bounding_boxes(folder.parent, metadata['id'], caixas_pendentes)
            result.update({"unidades": "coordenadas normalizadas [-1, 1]; tempo em segundos",
                           "cores_times_rgb": extrator.cores_times,
                           "trajetorias": [asdict(t) for t in trajetorias]})
        if metadata.get("detect_ball_actions", False) or not positions_requested:
            metadata["phase"] = "ball_actions"
            save_metadata(folder, metadata)
            try:
                detector = DetectorAcoesBola(dispositivo=dispositivo)
                result["ball_actions"] = {"status": "completed",
                                          "events": [asdict(a) for a in detector.processar(video_path)]}
            except Exception:
                logger.exception("Falha na detecção BAS da submissão %s", metadata["id"])
                if reprocessing:
                    raise
                result["ball_actions"] = {"status": "failed",
                                          "error": "Não foi possível detectar ações da bola."}
        else:
            result["ball_actions"] = {"status": "not_requested"}
        metadata["status"] = "completed"
        metadata.pop("reprocessing", None)
        metadata.pop("previous_result_available", None)
        database.save_result(folder, metadata, result)
        try:
            (folder / "trajectories.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            logger.exception("Não foi possível atualizar o arquivo de compatibilidade da submissão %s", metadata["id"])
    except Exception:
        logger.exception("Falha ao processar submissão %s", metadata["id"])
        if metadata.get("generate_positions", True):
            database.clear_bounding_boxes(folder.parent, metadata['id'])
        metadata.pop("reprocessing", None)
        metadata.pop("previous_result_available", None)
        if reprocessing and previous_result_available:
            metadata["status"] = "completed"
            metadata["reprocessing_error"] = "Não foi possível reprocessar o vídeo. Os resultados anteriores foram preservados."
        else:
            metadata["status"] = "failed"
            metadata["error"] = "Não foi possível calibrar ou processar o vídeo."
    save_metadata(folder, metadata)


@app.get("/api/submissions")
def list_submissions():
    return database.list_submissions(storage_root())


@app.get("/api/submissions/{submission_id}")
def get_submission(submission_id: str):
    if len(submission_id) != 32 or any(c not in "0123456789abcdef" for c in submission_id):
        raise HTTPException(404, "Submissão não encontrada.")
    root = storage_root()
    record = database.load(root, submission_id)
    if record is None:
        folder = root / submission_id
        try:
            metadata = json.loads((folder / "submission.json").read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise HTTPException(404, "Submissão não encontrada.") from exc
        database.save_metadata(folder, metadata)
        result_path = folder / "trajectories.json"
        if metadata["status"] == "completed" and result_path.exists():
            database.save_result(folder, metadata, json.loads(result_path.read_text(encoding="utf-8")))
        record = database.load(root, submission_id)
    metadata, result, teams = record
    response = {"id": submission_id, "status": metadata["status"],
                "calibration_type": metadata.get("calibration_type"), "teams": teams}
    for key in ("progress", "phase", "field_data", "video_metadata", "video_filename", "created_at", "reprocessing_error"):
        if key in metadata:
            response[key] = metadata[key]
    if metadata["status"] == "completed" and result is not None:
        response.update(result)
    elif metadata["status"] == "failed":
        response["error"] = metadata.get("error", "Não foi possível processar o vídeo.")
    return response


@app.post("/api/submissions/{submission_id}/reprocess", status_code=202)
def reprocess_submission(submission_id: str, background_tasks: BackgroundTasks):
    get_submission(submission_id)
    root = storage_root()
    metadata = database.get_metadata(root, submission_id)
    folder = root / submission_id
    if not (folder / Path(metadata['video_file']).name).is_file():
        raise HTTPException(409, "O vídeo original não está disponível para reprocessamento.")
    claimed = database.claim_reprocessing(root, submission_id)
    if claimed is False:
        raise HTTPException(409, "Esta análise já está sendo processada.")
    if claimed is None:
        raise HTTPException(404, "Submissão não encontrada.")
    background_tasks.add_task(process_submission, folder)
    return {"id": submission_id, "status": "received"}


@app.delete("/api/submissions/{submission_id}")
def delete_submission(submission_id: str):
    if len(submission_id) != 32 or any(c not in "0123456789abcdef" for c in submission_id):
        raise HTTPException(404, "Submissão não encontrada.")
    root = storage_root()
    folder = root / submission_id
    staged = root / f".deleting-{submission_id}-{uuid4().hex}"
    renamed = False
    try:
        with database.connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT metadata FROM submissions WHERE id=?', (submission_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "Submissão não encontrada.")
            metadata = json.loads(row['metadata'])
            if metadata['status'] in ('received', 'processing'):
                raise HTTPException(409, "Não é possível excluir uma análise em processamento.")
            if folder.is_symlink():
                raise HTTPException(409, "A pasta da análise não é uma pasta local válida.")
            if folder.exists():
                folder.rename(staged)
                renamed = True
            db.execute('DELETE FROM submissions WHERE id=?', (submission_id,))
    except Exception:
        if renamed:
            staged.rename(folder)
        raise
    if renamed:
        try:
            shutil.rmtree(staged)
        except OSError:
            logger.exception("Partida excluída, mas não foi possível remover seus arquivos em %s", staged)
            return {"deleted": True, "files_removed": False}
    return {"deleted": True, "files_removed": True}


class TeamData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    team: Literal[0, 1]
    name: str | None = Field(default=None, max_length=100)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    score: StrictInt | None = Field(default=None, ge=0, le=999)


class TeamsUpdate(BaseModel):
    teams: list[TeamData] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def validate_teams(self):
        if {t.team for t in self.teams} != {0, 1}:
            raise ValueError("Informe os dois times uma vez cada.")
        return self


@app.put("/api/submissions/{submission_id}/teams")
def put_teams(submission_id: str, payload: TeamsUpdate):
    get_submission(submission_id)
    database.update_teams(storage_root(), submission_id, payload.teams)
    return get_submission(submission_id)


@app.get("/api/submissions/{submission_id}/video")
def submission_video(submission_id: str):
    get_submission(submission_id)
    metadata, _, _ = database.load(storage_root(), submission_id)
    path = storage_root() / submission_id / Path(metadata["video_file"]).name
    if not path.is_file():
        raise HTTPException(404, "Vídeo não encontrado.")
    return FileResponse(path)


@app.get("/api/submissions/{submission_id}/camera")
def submission_camera(submission_id: str):
    get_submission(submission_id)
    with database.connect(storage_root()) as db:
        row = db.execute("SELECT camera FROM submissions WHERE id=?", (submission_id,)).fetchone()
    if row is None or row['camera'] is None:
        raise HTTPException(404, "Calibração não encontrada.")
    from fastapi.responses import Response
    return Response(content=row['camera'], media_type="application/yaml")


@app.post("/api/submissions", status_code=201)
async def create_submission(
    background_tasks: BackgroundTasks,
    video: Annotated[UploadFile, File()],
    calibration_type: Annotated[Literal["field", "camera"] | None, Form()] = None,
    generate_positions: Annotated[bool, Form()] = True,
    processing_fps: Annotated[int, Form()] = 30,
    detect_ball_actions: Annotated[bool, Form()] = False,
    field_data: Annotated[str | None, Form()] = None,
    camera: Annotated[UploadFile | None, File()] = None,
):
    if processing_fps not in (15, 30, 60):
        raise HTTPException(422, "A taxa de processamento deve ser 15, 30 ou 60 FPS.")
    suffix = Path(video.filename or "").suffix.lower()
    if suffix not in {".mp4", ".mov", ".webm", ".m4v"}:
        raise HTTPException(422, "Formato de vídeo não suportado.")
    field = None
    if not generate_positions:
        if calibration_type is not None or field_data is not None or camera is not None:
            raise HTTPException(422, "Não envie calibração quando as posições não forem solicitadas.")
        detect_ball_actions = True
    elif calibration_type == "field":
        if not field_data or camera is not None:
            raise HTTPException(422, "Informe as marcações do campo, sem arquivo de câmera.")
        try:
            field = FieldData.model_validate_json(field_data)
        except ValidationError as exc:
            raise HTTPException(422, "Marcações inválidas: " + str(exc)) from exc
    elif calibration_type != "camera" or not camera or field_data is not None or Path(camera.filename or "").suffix.lower() not in {".yaml", ".yml"}:
        raise HTTPException(422, "Informe um arquivo YAML de câmera, sem marcações de campo.")

    root = storage_root()
    submission_id = uuid4().hex
    target = root / submission_id
    staging = root / ("." + submission_id + ".tmp")
    try:
        root.mkdir(parents=True, exist_ok=True)
        staging.mkdir()
        size = 0
        with (staging / ("video" + suffix)).open("wb") as output:
            while chunk := await video.read(1024 * 1024):
                size += len(chunk)
                output.write(chunk)
        if size == 0:
            raise HTTPException(422, "O vídeo está vazio.")
        if camera:
            content = await camera.read(1024 * 1024 + 1)
            if not content or len(content) > 1024 * 1024:
                raise HTTPException(422, "O arquivo de câmera deve ter entre 1 byte e 1 MiB.")
            (staging / "camera.yaml").write_bytes(content)
        metadata = {"id": submission_id, "created_at": datetime.now(timezone.utc).isoformat(), "video_filename": Path(video.filename or '').name,
                    "video_file": "video" + suffix, "video_size_bytes": size,
                    "calibration_type": calibration_type,
                    "processing_fps": processing_fps,
                    "detect_ball_actions": detect_ball_actions,
                    "generate_positions": generate_positions,
                    "field_data": field.model_dump(exclude_none=True) if field else None,
                    "camera_file": "camera.yaml" if camera else None, "status": "received"}
        (staging / "submission.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        staging.rename(target)
        database.save_metadata(target, metadata)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        await video.close()
        if camera:
            await camera.close()
    background_tasks.add_task(process_submission, target)
    return {"id": submission_id, "status": "received", "calibration_type": calibration_type}


# Chunked uploads avoid creating a second full-size multipart temporary file.
UPLOAD_CHUNK_BYTES = 4 * 1024 * 1024


@app.get('/api/uploads')
def list_uploads():
    root = storage_root()
    if not root.exists():
        return []
    uploads = []
    for folder in root.glob('.upload-*'):
        upload_id = folder.name.removeprefix('.upload-')
        if len(upload_id) != 32 or any(c not in '0123456789abcdef' for c in upload_id) or not folder.is_dir() or folder.is_symlink():
            continue
        try:
            metadata = json.loads((folder / 'upload.json').read_text(encoding='utf-8'))
            filename = Path(metadata['video_file']).name
            offset = (folder / filename).stat().st_size
            total = metadata['video_size_bytes']
            if not isinstance(total, int) or total <= 0 or not 0 <= offset <= total:
                continue
            uploads.append({'id': upload_id, 'filename': metadata['video_filename'], 'size': total, 'offset': offset})
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning('Não foi possível ler o envio pendente %s', upload_id)
    return uploads


def upload_folder(upload_id: str) -> Path:
    if len(upload_id) != 32 or any(c not in '0123456789abcdef' for c in upload_id):
        raise HTTPException(404, 'Envio não encontrado.')
    folder = storage_root() / ('.upload-' + upload_id)
    if not folder.is_dir() or folder.is_symlink():
        raise HTTPException(404, 'Envio não encontrado.')
    return folder


@app.post('/api/uploads', status_code=201)
async def start_upload(
    filename: Annotated[str, Form()], size: Annotated[int, Form()],
    calibration_type: Annotated[Literal['field', 'camera'] | None, Form()] = None,
    generate_positions: Annotated[bool, Form()] = True,
    processing_fps: Annotated[int, Form()] = 30,
    detect_ball_actions: Annotated[bool, Form()] = False,
    field_data: Annotated[str | None, Form()] = None,
    camera: Annotated[UploadFile | None, File()] = None,
):
    suffix = Path(filename).suffix.lower()
    if suffix not in {'.mp4', '.mov', '.webm', '.m4v'} or size <= 0:
        raise HTTPException(422, 'Informe um vídeo não vazio em formato compatível.')
    if processing_fps not in (15, 30, 60):
        raise HTTPException(422, 'A taxa de processamento deve ser 15, 30 ou 60 FPS.')
    field = None
    if not generate_positions:
        if calibration_type is not None or field_data is not None or camera is not None:
            raise HTTPException(422, 'Não envie calibração quando as posições não forem solicitadas.')
        detect_ball_actions = True
    elif calibration_type == 'field':
        if not field_data or camera is not None:
            raise HTTPException(422, 'Informe as marcações do campo, sem arquivo de câmera.')
        try:
            field = FieldData.model_validate_json(field_data)
        except ValidationError as exc:
            raise HTTPException(422, 'Marcações inválidas: ' + str(exc)) from exc
    elif calibration_type != 'camera' or not camera or field_data is not None or Path(camera.filename or '').suffix.lower() not in {'.yaml', '.yml'}:
        raise HTTPException(422, 'Informe um arquivo YAML de câmera, sem marcações de campo.')
    content = await camera.read(1024 * 1024 + 1) if camera else None
    if camera:
        await camera.close()
        if not content or len(content) > 1024 * 1024:
            raise HTTPException(422, 'O arquivo de câmera deve ter entre 1 byte e 1 MiB.')
    root = storage_root()
    root.mkdir(parents=True, exist_ok=True)
    if size + 64 * 1024 * 1024 > shutil.disk_usage(root).free:
        raise HTTPException(507, 'Espaço insuficiente no servidor para guardar o vídeo.')
    upload_id = uuid4().hex
    folder = root / ('.upload-' + upload_id)
    folder.mkdir()
    metadata = {'id': upload_id, 'video_filename': Path(filename).name, 'video_file': 'video' + suffix,
                'video_size_bytes': size, 'calibration_type': calibration_type, 'processing_fps': processing_fps,
                'detect_ball_actions': detect_ball_actions, 'generate_positions': generate_positions,
                'field_data': field.model_dump(exclude_none=True) if field else None,
                'camera_file': 'camera.yaml' if content else None}
    try:
        (folder / 'upload.json').write_text(json.dumps(metadata, ensure_ascii=False), encoding='utf-8')
        (folder / metadata['video_file']).touch()
        if content:
            (folder / 'camera.yaml').write_bytes(content)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return {'id': upload_id, 'chunk_size': UPLOAD_CHUNK_BYTES}


@app.put('/api/uploads/{upload_id}')
async def upload_chunk(upload_id: str, request: Request, offset: int):
    folder = upload_folder(upload_id)
    metadata = json.loads((folder / 'upload.json').read_text(encoding='utf-8'))
    length = request.headers.get('content-length')
    if not length or not length.isdecimal() or not 0 < int(length) <= UPLOAD_CHUNK_BYTES:
        raise HTTPException(413, 'Parte do vídeo inválida ou grande demais.')
    data = await request.body()
    if len(data) != int(length):
        raise HTTPException(400, 'Parte do vídeo incompleta.')
    path = folder / metadata['video_file']
    current = path.stat().st_size
    # A response can be lost after the write; accept an identical repeated chunk.
    if offset < current and offset >= 0 and offset + len(data) <= current:
        with path.open('rb') as saved:
            saved.seek(offset)
            if saved.read(len(data)) == data:
                return {'offset': current}
    if offset != current or current + len(data) > metadata['video_size_bytes']:
        raise HTTPException(409, f'Posição de envio inválida; esperados {current} bytes.')
    try:
        with path.open('ab') as output:
            output.write(data)
    except OSError as exc:
        with path.open('r+b') as output:
            output.truncate(current)
        raise HTTPException(507, 'Não foi possível gravar a parte do vídeo no servidor.') from exc
    return {'offset': current + len(data)}


@app.post('/api/uploads/{upload_id}/complete', status_code=201)
def complete_upload(upload_id: str, background_tasks: BackgroundTasks):
    folder = upload_folder(upload_id)
    metadata = json.loads((folder / 'upload.json').read_text(encoding='utf-8'))
    if (folder / metadata['video_file']).stat().st_size != metadata['video_size_bytes']:
        raise HTTPException(409, 'O envio do vídeo ainda não está completo.')
    metadata.update(created_at=datetime.now(timezone.utc).isoformat(), status='received')
    (folder / 'submission.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
    (folder / 'upload.json').unlink()
    target = storage_root() / upload_id
    folder.rename(target)
    try:
        database.save_metadata(target, metadata)
    except Exception:
        target.rename(folder)
        (folder / 'upload.json').write_text(json.dumps(metadata, ensure_ascii=False), encoding='utf-8')
        raise
    background_tasks.add_task(process_submission, target)
    return {'id': upload_id, 'status': 'received'}


@app.delete('/api/uploads/{upload_id}', status_code=204)
def cancel_upload(upload_id: str):
    shutil.rmtree(upload_folder(upload_id))
