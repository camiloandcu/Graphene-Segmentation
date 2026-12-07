"""Bounded local screening with per-result provenance and durable exports."""
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import logging
import threading
from time import perf_counter
from zipfile import ZIP_STORED, ZipFile

from app.services.local_models import INSTALL_ACTION, ModelError, runtime_available
from app.services.workspace import WorkspaceError

MAX_UPLOAD = 32 * 1024 * 1024
MAX_PIXELS = 8_000_000
RESULT_KIND = "screening-v1"
logger = logging.getLogger(__name__)


def png(image):
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class Screening:
    def __init__(self, models):
        self.models = models
        self.workspace = models.workspace
        self.slot = threading.Lock()
        self.session = None
        self.model_id = None

    @contextmanager
    def job(self):
        if not self.slot.acquire(blocking=False):
            raise ModelError("screening_busy", "Another image is processing. Wait, then retry.", 409)
        try:
            yield
        finally:
            self.slot.release()

    def model(self, identity):
        if not runtime_available():
            raise ModelError("missing_runtime", INSTALL_ACTION, 503)
        store = self.workspace
        with store._thread_lock, store._connection() as connection:
            row = connection.execute(
                "SELECT artifact_id, bundle_sha256, documents FROM models WHERE model_id=?",
                (identity,),
            ).fetchone()
            if row is None:
                raise ModelError("unknown_model", "Choose an imported model before screening.", 404)
            artifact = store.lookup(row["artifact_id"])
            if artifact is None or artifact.sha256 != row["bundle_sha256"]:
                raise ModelError("model_unavailable", "The requested model package is unavailable.", 409)
            if identity != self.model_id:
                from graphene_model_contract.inference import cpu_session
                try:
                    data = store.read(row["artifact_id"])
                except WorkspaceError:
                    raise ModelError("model_unavailable", "The requested model package is unavailable.", 409) from None
                with ZipFile(BytesIO(data)) as bundle:
                    graph = bundle.read("model.onnx")
                try:
                    session = cpu_session(graph)
                except Exception:
                    logger.exception("Could not initialize screening model %s", identity)
                    raise ModelError("model_runtime", "The selected model could not start. Check Models and retry.", 503) from None
                self.session, self.model_id = session, identity
        return self.session, row

    def predict(self, data, filename, identity):
        if not runtime_available():
            raise ModelError("missing_runtime", INSTALL_ACTION, 503)
        import numpy as np
        from PIL import Image, ImageOps, UnidentifiedImageError
        from graphene_model_contract.contract import Manifest
        from graphene_model_contract.errors import ContractError
        from graphene_model_contract.geometry import GeometryLimits
        from graphene_model_contract.inference import predict_mask

        start = perf_counter()
        try:
            with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
                if image.width * image.height > MAX_PIXELS:
                    raise ModelError("image_limit", "Use an image of at most 8 megapixels.", 413)
                if getattr(image, "n_frames", 1) != 1:
                    raise ModelError("invalid_image", "Choose a single-frame PNG or JPEG.")
                # Pillow can expose a 16-bit RGB PNG as RGB after implicit conversion.
                # Inspect the validated PNG's IHDR bit-depth byte before decoding.
                if image.format == "PNG" and data[24] > 8:
                    raise ModelError("image_depth", "Export higher-bit-depth images as 8-bit PNG or JPEG before screening.")
                extension = {"PNG": "png", "JPEG": "jpg"}[image.format]
                oriented = ImageOps.exif_transpose(image).convert("RGB")
        except Image.DecompressionBombError:
            raise ModelError("image_limit", "Use an image of at most 8 megapixels.", 413) from None
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
            raise ModelError("invalid_image", "Choose a readable PNG or JPEG image.") from None

        session, row = self.model(identity)
        manifest = Manifest.model_validate_json(json.dumps(json.loads(row["documents"])["manifest"]))
        try:
            raw = predict_mask(np.asarray(oriented), manifest, session, GeometryLimits(MAX_PIXELS, 512))
        except ContractError as error:
            raise ModelError(error.code, str(error)) from None
        except Exception:
            logger.exception("Could not execute screening model %s", identity)
            raise ModelError("model_runtime", "The selected model could not process the image. Retry or check Models.", 503) from None

        counts = np.bincount(raw.reshape(-1), minlength=3).tolist()
        palette = [channel for item in manifest.classes for channel in item.color]
        indexed = Image.fromarray(raw)
        indexed.putpalette(palette + [0] * (768 - len(palette)))
        rgba = np.asarray([(0, 0, 0, 0), *[(*item.color, 255) for item in manifest.classes[1:]]], dtype=np.uint8)
        summary = {
            "filename": filename,
            "image_sha256": sha256(data).hexdigest(),
            "width": oriented.width,
            "height": oriented.height,
            "class_pixels": counts,
            "few_layer_fraction": counts[1] / sum(counts),
            "model_id": identity,
            "model_name": manifest.name,
            "model_version": manifest.model_version,
            "bundle_sha256": row["bundle_sha256"],
            "model_sha256": manifest.artifact.sha256,
            "checkpoint": manifest.provenance.checkpoint.model_dump(),
            "decision": manifest.decision.model_dump(),
            "geometry": manifest.geometry.model_dump(),
            "class_colors": [item.color for item in manifest.classes],
        }
        buffer = BytesIO()
        with ZipFile(buffer, "w", compression=ZIP_STORED) as archive:
            archive.writestr(f"source.{extension}", data)
            archive.writestr("original.png", png(oriented))
            archive.writestr("mask.png", png(indexed))
            archive.writestr("overlay.png", png(Image.fromarray(rgba[raw])))
            summary["processing_ms"] = round((perf_counter() - start) * 1000)
            archive.writestr("summary.json", json.dumps(summary, ensure_ascii=False, indent=2))
        artifact = self.workspace.publish(buffer.getvalue(), {"kind": RESULT_KIND})
        return {"result_id": artifact.id, **summary}

    def result(self, identity):
        artifact = self.workspace.lookup(identity)
        if artifact is None or artifact.metadata.get("kind") != RESULT_KIND:
            raise ModelError("result_unavailable", "The saved screening result is unavailable.", 404)
        try:
            return self.workspace.read(identity)
        except WorkspaceError:
            raise ModelError("result_unavailable", "The saved screening result is unavailable.", 404) from None
