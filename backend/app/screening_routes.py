"""Local screening HTTP endpoints, separate from the legacy registry."""
import asyncio
from io import BytesIO
import json
from tempfile import SpooledTemporaryFile
from typing import Annotated, Literal
from uuid import UUID
from zipfile import ZIP_STORED, ZipFile

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.requests import ClientDisconnect

from app.local_model_routes import owned_thread
from app.services.local_models import ModelError
from app.services.screening import MAX_UPLOAD

router = APIRouter(prefix="/api/screening")


@router.post("/{model_id}")
async def predict(request: Request, model_id: UUID, filename: Annotated[str, Query(min_length=1, max_length=255)]):
    service = request.app.state.screening

    async def receive():
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_UPLOAD:
                raise ModelError("upload_limit", "Use a file no larger than 32 MiB.", 413)
            data.extend(chunk)
        return bytes(data)

    with service.job():
        try:
            data = await asyncio.wait_for(receive(), timeout=60)
        except TimeoutError:
            raise ModelError("upload_timeout", "Upload took too long. Retry the image.", 408) from None
        except ClientDisconnect:
            raise ModelError("upload_interrupted", "Upload was interrupted. Retry the image.", 400) from None
        return await owned_thread(service.predict, data, filename, str(model_id))


@router.get("/results/{result_id}/{member}")
def result(
    request: Request,
    result_id: str,
    member: Literal["original.png", "mask.png", "overlay.png", "result.zip"],
    download: bool = False,
):
    data = request.app.state.screening.result(result_id)
    if member == "result.zip":
        return Response(data, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="graphene-{result_id}.zip"',
        })
    with ZipFile(BytesIO(data)) as archive:
        headers = {"Cache-Control": "private, max-age=3600"}
        if download:
            headers["Content-Disposition"] = f'attachment; filename="graphene-{result_id}-{member}"'
        return Response(archive.read(member), media_type="image/png", headers=headers)


class BatchExport(BaseModel):
    results: list[UUID] = Field(min_length=1, max_length=100)


@router.post("/exports/batch")
def batch_export(request: Request, batch: BatchExport):
    if len(set(batch.results)) != len(batch.results):
        raise ModelError("duplicate_result", "A batch export cannot include a result twice.")
    service = request.app.state.screening
    file = SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
    try:
        with service.job(), ZipFile(file, mode="w", compression=ZIP_STORED) as output:
            summary = []
            for rank, identity in enumerate(batch.results, start=1):
                with ZipFile(BytesIO(service.result(identity.hex))) as result:
                    member = f"{rank:03d}-{identity.hex}.png"
                    output.writestr(member, result.read("mask.png"))
                    summary.append({"rank": rank, "result_id": identity.hex, "mask": member,
                                    **json.loads(result.read("summary.json"))})
            output.writestr("ranking.json", json.dumps(summary, ensure_ascii=False, indent=2))
        file.seek(0)
    except BaseException:
        file.close()
        raise

    def stream():
        with file:
            for block in iter(lambda: file.read(1024 * 1024), b""):
                yield block

    return StreamingResponse(stream(), media_type="application/zip", headers={
        "Content-Disposition": 'attachment; filename="graphene-masks.zip"',
    })
