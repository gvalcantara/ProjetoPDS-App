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

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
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
    metadata = json.loads((folder / "submission.json").read_text(encoding="utf-8"))
    try:
        metadata["status"] = "processing"
        save_metadata(folder, metadata)
        video_path = folder / metadata["video_file"]
        dispositivo = os.environ.get("HATTRICK_DEVICE") or None
        positions_requested = metadata.get("generate_positions", True)
        result = {"positions_requested": positions_requested}
        if positions_requested:
            camera_path = folder / "camera.yaml"
            with LeitorVideo(video_path) as video:
                info = video.metadados()
            metadata["video_metadata"] = {"width": info.largura, "height": info.altura, "fps": info.fps, "total_frames": info.total_quadros}
            if metadata["calibration_type"] == "field":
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
                result["ball_actions"] = {"status": "failed",
                                          "error": "Não foi possível detectar ações da bola."}
        else:
            result["ball_actions"] = {"status": "not_requested"}
        metadata["status"] = "completed"
        database.save_result(folder, metadata, result)
        (folder / "trajectories.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        logger.exception("Falha ao processar submissão %s", metadata["id"])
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
    for key in ("progress", "phase", "field_data", "video_metadata", "video_filename", "created_at"):
        if key in metadata:
            response[key] = metadata[key]
    if metadata["status"] == "completed" and result is not None:
        response.update(result)
    elif metadata["status"] == "failed":
        response["error"] = metadata.get("error", "Não foi possível processar o vídeo.")
    return response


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
