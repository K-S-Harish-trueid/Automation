"""Job lifecycle: create, listing, progress, final/audit downloads."""
import threading
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .. import generated_records_db, store
from ..background import _run_in_background
from ..upload_check import UploadBlocked
from ..helpers import (
    _current_stage,
    _phase_progress,
    _public_job_status,
    _require_job,
)
from ..xlsx_export import _workbook_summary, _write_flat_xlsx, _write_single_sheet_xlsx

router = APIRouter()

# One lock per job for building final.xlsx. A second Download click while
# the first build is still running waits here and then gets the finished
# file, instead of starting a second build that halves both builds' CPU.
_FINAL_LOCKS: dict[str, threading.Lock] = {}
_FINAL_LOCKS_GUARD = threading.Lock()


def _final_lock(job_id: str) -> threading.Lock:
    with _FINAL_LOCKS_GUARD:
        return _FINAL_LOCKS.setdefault(job_id, threading.Lock())


@router.post("/api/jobs")
async def create_job(file: UploadFile = File(...)):
    raw = await file.read()
    warnings: list = []
    try:
        job_id = store.create_job(raw, file.filename, warnings_out=warnings)
    except UploadBlocked as e:
        raise HTTPException(400, {"message": str(e), "upload_check": e.result})
    except ValueError as e:
        raise HTTPException(400, str(e))

    store.try_begin_processing(job_id)
    status = store.get_status(job_id)
    step_index, total, percent = _phase_progress(status, status["stage_index"])
    store.set_progress(
        job_id, status="processing", current_step_index=step_index,
        total_steps=total, current_step_name="Starting…", percent=percent,
    )
    _run_in_background(job_id, resolve_gate=lambda: None)
    return {"job_id": job_id, "status": "processing", "upload_warnings": warnings}


@router.post("/api/uploads/raw-preview")
async def raw_upload_preview(file: UploadFile = File(...)):
    raw = await file.read()
    try:
        return store.preview_raw_upload(raw, file.filename)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/jobs")
def list_jobs(stage_id: str | None = None):
    return {"jobs": store.list_job_summaries(stage_id)}


@router.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    return _public_job_status(_require_job(job_id))


@router.get("/api/jobs/{job_id}/progress")
def job_progress(job_id: str):
    _require_job(job_id)
    return store.get_progress(job_id)


@router.get("/api/jobs/{job_id}/raw-upload")
def download_raw_upload(job_id: str):
    _require_job(job_id)
    path = store.get_raw_upload_path(job_id)
    if path is None:
        raise HTTPException(404, "Raw upload file is not available for this job")
    return FileResponse(path, filename=f"{job_id}_raw_upload{path.suffix}")


@router.get("/api/jobs/{job_id}/raw-upload/summary")
def summary_raw_upload(job_id: str):
    _require_job(job_id)
    path = store.get_raw_upload_path(job_id)
    if path is None:
        raise HTTPException(404, "Raw upload file is not available for this job")
    return _workbook_summary(path)


def _write_and_get_generated_records_path(job_id: str) -> Path:
    """Freeze this job's generated_records rows (auto-filled
    addresses -- see generated_records_db.py) as a standalone
    xlsx in the job folder, same freeze-once-reuse-after shape as
    K2_Data_Audit.xlsx below. Always (re)written together with final.xlsx
    in _write_and_get_final_path -- see there -- so the two never drift out
    of sync with each other."""
    records_df = generated_records_db.fetch_for_job(job_id)
    out_path = store.JOBS_DIR / job_id / "K2_Generated_Records.xlsx"
    _write_single_sheet_xlsx(records_df, out_path, "Sheet1")
    return out_path


def _final_is_current(out_dir: Path) -> bool:
    """final.xlsx (and its K2_Generated_Records.xlsx twin) already built
    from the job's current data: both exist and are newer than
    working.parquet and status.json, which persist() rewrites on every data
    change, including a checkpoint rollback."""
    outs = [out_dir / "final.xlsx", out_dir / "K2_Generated_Records.xlsx"]
    srcs = [out_dir / "working.parquet", out_dir / "status.json"]
    if not all(p.exists() for p in outs + srcs):
        return False
    return min(p.stat().st_mtime for p in outs) >= max(p.stat().st_mtime for p in srcs)


def _write_and_get_final_path(job_id: str) -> Path:
    status = _require_job(job_id)
    stage = _current_stage(status)
    if stage is None or stage["type"] != "done":
        raise HTTPException(400, "pipeline is not finished yet")

    out_dir = store.JOBS_DIR / job_id
    out_path = out_dir / "final.xlsx"
    with _final_lock(job_id):
        if store.is_processing(job_id) or not _final_is_current(out_dir):
            df = store.get_df(job_id)
            # write to a temp name, then swap in, so a half-written file is
            # never served or mistaken for a finished one
            tmp = out_dir / "final.xlsx.tmp"
            _write_flat_xlsx(df, tmp)
            _write_and_get_generated_records_path(job_id)
            tmp.replace(out_path)
    return out_path


@router.get("/api/jobs/{job_id}/download")
def download_final(job_id: str):
    out_path = _write_and_get_final_path(job_id)
    return FileResponse(out_path, filename=f"{job_id}_final.xlsx")


@router.get("/api/jobs/{job_id}/download/summary")
def summary_final(job_id: str):
    # Same lesson as summary_audit above: writing the full xlsx via openpyxl
    # just to read the row count back out measured 37s for ~73k rows (this
    # renders eagerly on the Done screen, so that's not acceptable). The
    # count is just len(df); the in-memory dataframe already has it.
    status = _require_job(job_id)
    stage = _current_stage(status)
    if stage is None or stage["type"] != "done":
        raise HTTPException(400, "pipeline is not finished yet")
    row_count = len(store.get_df(job_id))
    return {"sheets": [{"name": "Final Output", "rows": row_count}], "total_rows": row_count}


@router.get("/api/jobs/{job_id}/audit")
def audit_history(job_id: str):
    _require_job(job_id)
    events = store.read_audit_events(job_id)
    return {"count": len(events), "events": events[-250:]}


def _write_and_get_audit_path(job_id: str) -> Path:
    _require_job(job_id)
    events = store.read_audit_events(job_id)
    columns = [
        "account_number", "field", "old_value", "new_value", "stage", "operator",
        "time", "reason", "source_file", "label",
    ]
    audit_df = pd.DataFrame(events, columns=columns)
    out_path = store.JOBS_DIR / job_id / "K2_Data_Audit.xlsx"
    _write_single_sheet_xlsx(audit_df, out_path, "Sheet1")
    return out_path


@router.get("/api/jobs/{job_id}/audit/download")
def download_audit(job_id: str):
    out_path = _write_and_get_audit_path(job_id)
    return FileResponse(out_path, filename=f"{job_id}_audit.xlsx")


@router.get("/api/jobs/{job_id}/audit/download/summary")
def summary_audit(job_id: str):
    # Deliberately NOT _write_and_get_audit_path + _workbook_summary here --
    # that writes the full xlsx via openpyxl just to read the row count back
    # out of it, which is fine for a few hundred rows but measured 2 whole
    # minutes on a job with ~545k audit events (an account can pick up many
    # events across a job's full run, so this adds up fast). store's own
    # count_audit_events is a plain line count, no per-line json.loads and
    # no xlsx roundtrip -- built for exactly this "just need the number" case.
    _require_job(job_id)
    row_count = store.count_audit_events(job_id)
    return {"sheets": [{"name": "Sheet1", "rows": row_count}], "total_rows": row_count}
