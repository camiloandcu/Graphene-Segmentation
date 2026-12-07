"""CPU inference using the validated package's geometry and decision."""
from ..geometry import (
    GeometryLimits, TileAccumulator, decide, prepare_letterbox, prepare_tiles, restore_letterbox,
)


def cpu_session(graph):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    return ort.InferenceSession(graph, sess_options=options, providers=["CPUExecutionProvider"])


def mask_from_logits(rgb, manifest, run, limits=GeometryLimits()):
    """Run a single image using a callable that accepts its prepared tensor."""
    if manifest.geometry.mode == "letterbox":
        item = prepare_letterbox(rgb, manifest, limits)
        logits = restore_letterbox(run(item.tensor), item.geometry, limits)
    else:
        accumulator = TileAccumulator(rgb.shape[:2], manifest, limits)
        for item in prepare_tiles(rgb, manifest, limits):
            accumulator.add(run(item.tensor), item.geometry)
        logits = accumulator.finish()
    return decide(logits, manifest, limits)


def predict_mask(rgb, manifest, session, limits=GeometryLimits()):
    def run(tensor):
        return session.run([manifest.output.name], {manifest.input.name: tensor})[0]

    return mask_from_logits(rgb, manifest, run, limits)
