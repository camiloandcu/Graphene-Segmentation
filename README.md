# Graphene Workspace

Graphene Workspace screens optical micrographs for few-layer graphene. Analyze
one image or a batch, compare the original image with its predicted
segmentation, and export a ranked list for follow-up. Inference runs locally on
the CPU. Training and evaluation run separately.

The [lab dataset audit](docs/review/wi03/00_INDEX.md) now records the supplied
40-image export's label support, conflicts and evaluation limitations. It supports
conditional pilot planning; it does not establish an independent test benchmark.

For trainers, the [offline dataset workflow](docs/13_VALIDATED_DATASETS.md)
validates the COCO export, preserves canonical classes/provenance and enforces
reviewed split decisions. The [current v3 review](docs/review/wi06/01_DATASET_V3_REVIEW.md)
records refined labels on the same 40 images and grouped assignments. Coverage
remains uncertain. Partial-v2 preparation is implemented; laboratory visual labels and eight
background regions are stakeholder-confirmed. Real Colab training and replacement-runtime recovery are verified. Saved predictions cannot enter ground truth automatically.
Regional human review is a planned workflow, not an available feature.
The [training guide](docs/14_COLAB_BASELINE_TRAINING.md) explains the separate
CLI/notebook, masked validation metrics and verified checkpoint recovery.

## Run on Linux

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 24, and npm.
Internet is needed to install dependencies. Normal use is offline; Supabase/JWT
credentials and cloud accounts are not needed.

From the repository:

```bash
cd backend
uv sync --locked --no-dev --extra models --python 3.12
cd ../frontend
npm ci --registry=https://registry.npmjs.org --ignore-scripts --no-audit --no-fund
npm run build
cd ..
./scripts/start-local.sh
```

Open **http://127.0.0.1:8000**. Stop with **Ctrl+C**. Restart using the same launcher.
The server defaults to loopback and a single worker. Local ONNX inference uses
the CPU.

Data defaults to `~/.local/share/graphene-segmentation` (or the configured XDG data
directory). To choose another location:

```bash
GRAPHENE_WORKSPACE_DIR=/path/to/lab-workspace ./scripts/start-local.sh
```

See [local setup, backup and recovery](docs/09_LOCAL_WORKSPACE.md) before copying
or restoring a workspace. Existing Supabase and legacy model/MLflow data are
untouched; this version starts a separate local workspace.

## Analyze and review microscopy images

1. In **Analyze images**, choose or drop one or more PNG or JPEG files and check
   the queue. Each batch supports up to 100 images, 8 megapixels and 32 MiB per
   image. Convert higher-bit-depth PNGs to 8-bit before analysis.
2. Select **Find few-layer graphene**. **Review results** opens with the
   highest predicted coverage first. Coverage is the fraction of all image
   pixels assigned to the few-layer class.
3. Select a field and use **Compare**, **Original**, **Overlay**, or **Mask**.
   The viewer supports zoom and overlay opacity. Check failed images and retry
   them against the original model without clearing completed results.
4. Export the **Ranking CSV** and **Masks ZIP** for the batch, or use the
   image-level PNG and ZIP download links. The result ZIP contains the original,
   indexed mask, overlay and prediction metadata.

The batch queue remains available while the page is open. The workspace
retains saved result files and the selected model across restarts.

## Set up the segmentation model

In **Analysis settings**, import a compatible model package ZIP (maximum
256 MiB), review its details and choose **Select model**. Import preserves the
current selection. Identical ZIPs reuse the same entry. Changed packages require
a new model ID. Few-layer settings and any reported evaluation come from the
package. See [model management and recovery](docs/11_LOCAL_MODEL_MANAGEMENT.md).

For storage-only use, omit `--extra models`. The UI can still display saved
model details and guide installation of the optional runtime. The repository
contains no microscopy photos or trained weights.

## Development and verification

```bash
cd backend
uv sync --locked --python 3.12
.venv/bin/python -m pytest
cd ../frontend
npm run build
```

The supported suite is `backend/tests_local`; legacy cloud tests/screens are
retained as reference but are outside this runtime and its type-check entry graph.
The build includes TypeScript checking for the supported frontend. Vite development
uses `npm run dev` at http://127.0.0.1:3000 with the local backend running.

For model contract development, install the optional CPU validation runtime and
run its shared tests alongside the local app tests:

```bash
cd backend
uv sync --locked --extra models --python 3.12
.venv/bin/python -m pytest tests_local ../packages/graphene-model-contract/tests
```

See the [portable model contract](docs/10_PORTABLE_MODEL_CONTRACT.md) for package
requirements, standalone installation, synthetic examples, and resource limits.

- [Product, architecture and repair review](docs/review/00_INDEX.md)
- [Work Items and GitHub Issues](docs/review/08_GITHUB_WORK_ITEMS.md)
- [WI-01 verification evidence](docs/review/09_WI_01_VERIFICATION.md)
- [WI-02 verification evidence](docs/review/10_WI_02_VERIFICATION.md)
- [WI-03 dataset audit evidence](docs/review/11_WI_03_VERIFICATION.md)
- [WI-04 model management evidence](docs/review/12_WI_04_VERIFICATION.md)
- [WI-05 validated dataset evidence](docs/review/13_WI_05_VERIFICATION.md)

Work proceeds one approved OpenSpec change at a time. Implementation branches
link to their Issue, and PRs include the acceptance evidence and a closing link.
