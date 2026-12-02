"""CSV import (FR-1): the manager uploads carrier portal events and customer-service
tickets, and sees the history of past imports.

Managers only (the plan's roles table). The rules, checks and write order are in
app/exceptions/imports.py.

The file can be sent two ways; both work locally and in the Cloudflare Worker:
- multipart/form-data with the file in a field named `file` (an HTML file input,
  or fetch with FormData). The file's own name is kept.
- the raw CSV as the body, with Content-Type text/csv (fetch(url, {body: file})),
  and the name in `?filename=`.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from starlette.datastructures import UploadFile

from app.auth import User, require_manager
from app.db import Database, get_db
from app.exceptions import import_samples, imports
from app.import_schemas import ImportBatchDetailOut, ImportBatchListOut, ImportReportOut
from app.schemas import ErrorOut

router = APIRouter(prefix="/api/import", tags=["import"], dependencies=[Depends(require_manager)])

# Content types a raw CSV body may come with (Windows browsers label .csv files as Excel's).
RAW_TYPES = ("text/csv", "text/plain", "application/csv", "application/vnd.ms-excel", "application/octet-stream")
MULTIPART_SLACK = 16 * 1024  # room for the form's boundaries and part headers

UPLOAD_BODY = {
    "required": True,
    "content": {
        "multipart/form-data": {
            "schema": {"type": "object", "required": ["file"],
                       "properties": {"file": {"type": "string", "format": "binary"}}},
        },
        "text/csv": {"schema": {"type": "string"}},
    },
}


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def too_big() -> HTTPException:
    return HTTPException(status_code=413, detail=f"The file is too big: at most {imports.MAX_BYTES // 1024} KB")


async def read_upload(request: Request, filename: str | None) -> tuple[bytes, str]:
    """The uploaded file's bytes and name, from a multipart form or a raw CSV body."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > imports.MAX_BYTES + MULTIPART_SLACK:
        raise too_big()

    if content_type == "multipart/form-data":
        try:
            form = await request.form(max_files=1, max_fields=4)
        except Exception:  # a malformed form body
            raise HTTPException(status_code=422, detail="The form couldn't be read. Send the file in a field named file.")
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise HTTPException(status_code=422, detail="Send the CSV file in a form field named file")
        data = await upload.read(imports.MAX_BYTES + 1)
        return data, upload.filename or filename or ""

    if content_type in RAW_TYPES or not content_type:
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > imports.MAX_BYTES:
                raise too_big()
        return bytes(data), filename or ""

    raise HTTPException(status_code=415, detail="Send a CSV file: multipart/form-data (field file) or a text/csv body")


@router.post(
    "/events",
    response_model=ImportReportOut,
    status_code=201,
    openapi_extra={"requestBody": UPLOAD_BODY},
    responses={
        403: {"model": ErrorOut},
        413: {"model": ErrorOut, "description": "The file is over 256 KB"},
        415: {"model": ErrorOut, "description": "Not a form upload or a CSV body"},
        422: {"model": ErrorOut, "description": "The file can't be imported at all (nothing was saved)"},
    },
)
async def import_events(
    request: Request,
    filename: str | None = Query(None, max_length=200, description="The file's name, for a raw text/csv body"),
    user: User = Depends(require_manager),
    db: Database = Depends(get_db),
):
    """Import one CSV file of carrier portal events and customer-service tickets.

    Columns: `tracking_number,source,event_type,occurred_at,note,ticket_category`
    (any order). At most 256 KB and 500 rows.

    Each row is checked on its own: good rows are saved (a carrier event or a
    ticket, opening a case or joining the order's open one, as a live signal
    would), bad ones are listed in `errors` with their line and a reason. A row
    already imported (same order, event type and time; for a ticket, same order,
    time and words) is turned down, so uploading a file twice adds nothing.

    The file as a whole is refused (422, nothing saved) when it isn't UTF-8 CSV,
    misses a column, or has no rows or too many.
    """
    data, name = await read_upload(request, filename)
    try:
        return await imports.import_file(db, user.id, name, data, now())
    except imports.FileRejected as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None


@router.get("/batches", response_model=ImportBatchListOut)
async def list_batches(limit: int = Query(50, ge=1, le=200), db: Database = Depends(get_db)):
    """The import history, newest first: who uploaded which file, and how many rows were saved or turned down."""
    return await imports.list_batches(db, limit)


@router.get("/batches/{batch_id}", response_model=ImportBatchDetailOut, responses={404: {"model": ErrorOut}})
async def batch_detail(batch_id: int = Path(gt=0), db: Database = Depends(get_db)):
    """One import: its counts, the rows it turned down and why, and the events and tickets it added."""
    batch = await imports.batch_detail(db, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="No such import")
    return batch


@router.get("/samples/{name}", response_class=Response,
            responses={200: {"content": {"text/csv": {}}, "description": "The sample CSV file"}})
async def sample(name: str = Path(pattern="^(good|broken)$")):
    """A sample file to try the import with, its times counted back from now. `good` opens and
    updates cases on a freshly seeded database; `broken` shows one row error of each kind."""
    body = import_samples.render(name, now())
    return Response(body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="routewise-sample-{name}.csv"'})
