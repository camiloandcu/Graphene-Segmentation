import { CSSProperties, useEffect, useRef, useState } from "react";
import { Icon } from "./WorkspaceIcon";
import { currentView, View } from "./workspaceNavigation";
import { API_BASE_URL, apiFetch, LocalModel, Registry } from "./api";

interface Prediction {
  result_id: string;
  filename: string;
  image_sha256: string;
  width: number;
  height: number;
  few_layer_fraction: number;
  model_id: string;
  model_name: string;
  model_version: string;
  model_sha256: string;
  bundle_sha256: string;
  checkpoint: { status: string; value?: string };
  decision: Record<string, unknown>;
  geometry: Record<string, unknown>;
  class_colors: number[][];
}

interface Entry {
  id: number;
  file: File;
  result?: Prediction;
  error?: string;
}

const coverageFormat = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 2 });
const percent = (fraction: number) => fraction > 0 && fraction < 0.0001
  ? `<${coverageFormat.format(0.0001)}` : coverageFormat.format(fraction);

const asset = (result: Prediction, name: string) =>
  `${API_BASE_URL}/api/screening/results/${result.result_id}/${name}`;

function csvText(value: string | number) {
  const text = String(value);
  const safe = typeof value === "string" && /^[\s\u0000-\u001f]*[=+\-@]/.test(text) ? `'${text}` : text;
  return '"' + safe.replace(/"/g, '""') + '"';
}

function exportRanking(entries: Prediction[]) {
  const rows = [["rank", "image", "few_layer_fraction", "width", "height", "result_id", "image_sha256",
    "model_id", "model_version", "model_sha256", "bundle_sha256", "checkpoint", "decision", "geometry"]];
  const values = entries.map((r, index) => [
    index + 1, r.filename, r.few_layer_fraction, r.width, r.height, r.result_id, r.image_sha256,
    r.model_id, r.model_version, r.model_sha256, r.bundle_sha256, r.checkpoint.value ?? "",
    JSON.stringify(r.decision), JSON.stringify(r.geometry),
  ]);
  const url = URL.createObjectURL(new Blob([[...rows, ...values].map((row) => row.map(csvText).join(",")).join("\r\n")], {
    type: "text/csv;charset=utf-8",
  }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "graphene-ranking.csv";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const imageModes = ["Compare", "Original", "Overlay", "Mask"] as const;

// TypeScript 4.4 predates the native dialog methods used by the current browsers.
interface BatchDialog extends HTMLDialogElement {
  open: boolean;
  showModal(): void;
  close(): void;
}

function Preview({ result }: { result: Prediction }) {
  const [mode, setMode] = useState<typeof imageModes[number]>(() =>
    window.matchMedia("(max-width: 600px)").matches ? "Overlay" : "Compare");
  const [opacity, setOpacity] = useState(60);
  const [zoom, setZoom] = useState(100);
  const [failedAssets, setFailedAssets] = useState<Record<string, string[]>>({});
  const [attempt, setAttempt] = useState(0);
  const compare = mode === "Compare";
  const hasOverlay = compare || mode === "Overlay";
  const panels = compare ? ["Original", "Overlay"] : [mode];
  const resultKey = result.result_id;
  const visibleError = (failedAssets[resultKey] ?? []).some((file) =>
    mode === "Mask" ? file === "mask.png" : file === "original.png" || (hasOverlay && file === "overlay.png"));
  const failed = (file: string) => setFailedAssets((previous) =>
    ({ ...previous, [resultKey]: [...(previous[resultKey] ?? []), file] }));
  const source = (file: string) => `${asset(result, file)}${attempt ? `?retry=${attempt}` : ""}`;

  return <section aria-labelledby="image-title" className="screening-preview panel">
    <div className="inspection-heading">
      <div><h2 id="image-title">{result.filename}</h2><p className="model-note">{result.width} × {result.height} px</p></div>
      <div className="image-metric"><strong>{percent(result.few_layer_fraction)}</strong><span>Predicted few-layer coverage</span></div>
    </div>
    <div className="inspection-controls">
      <div className="segmented" role="group" aria-label="Image view">
        {imageModes.map((option) => <button key={option} type="button" aria-pressed={mode === option}
          onClick={() => setMode(option)}>{option}</button>)}
      </div>
      <div className="view-adjustments">
        {hasOverlay && <label className="screening-opacity">Opacity
          <input aria-label="Overlay opacity" type="range" min="0" max="100" value={opacity}
            onChange={(event) => setOpacity(Number(event.target.value))} />
          <output>{opacity}%</output>
        </label>}
        <label>Zoom <select value={zoom} onChange={(event) => setZoom(Number(event.target.value))}>
          <option value={100}>Fit</option><option value={150}>150%</option><option value={200}>200%</option>
        </select></label>
      </div>
    </div>
    {visibleError && <div className="notice notice-error preview-error" role="alert"><p>A saved image could not be loaded.</p>
      <button type="button" onClick={() => { setFailedAssets((previous) => ({ ...previous, [resultKey]: [] })); setAttempt(attempt + 1); }}>Reload preview</button></div>}
    <div className="microscope-viewport" key={`${resultKey}-${mode}`} tabIndex={0} role="region" aria-label="Scrollable microscopy images">
      <div className={`microscope-panes ${compare ? "compare" : ""}`} style={{ "--zoom": zoom / 100 } as CSSProperties}>
        {panels.map((panel) => {
          const file = panel === "Mask" ? "mask.png" : "original.png";
          return <figure key={panel} className="microscope-pane">
            <figcaption>{panel}</figcaption>
            <div className="microscope-image" style={{
              aspectRatio: `${result.width} / ${result.height}`,
              "--image-ratio": result.width / result.height,
            } as CSSProperties}>
              <img src={source(file)} alt={panel === "Mask" ? `Segmentation mask of ${result.filename}` :
                panel === "Overlay" ? `Micrograph with predicted segmentation of ${result.filename}` : `Original micrograph ${result.filename}`}
                onError={() => failed(file)} />
              {panel === "Overlay" && <img src={source("overlay.png")} alt="" className="mask-overlay"
                onError={() => failed("overlay.png")} style={{ opacity: opacity / 100 }} />}
            </div>
          </figure>;
        })}
      </div>
    </div>
    <div className="inspection-details">
      {mode !== "Original" && <ul className="screening-legend" aria-label="Segmentation classes">
        {[[1, "Few-layer graphene"], [2, "Bulk graphene"], [0, "Background"]].map(([index, label]) =>
          <li key={label}><i aria-hidden="true" style={index === 0 && hasOverlay ?
            undefined : { backgroundColor: `rgb(${result.class_colors[Number(index)].join(",")})` }} />
            {label}{index === 0 && hasOverlay ? " (transparent)" : ""}</li>)}
      </ul>}
      <p className="model-note">Model <strong>{result.model_name}</strong> / {result.model_version}</p>
      <div className="inline-downloads" aria-label="Selected image downloads">
        <a href={`${asset(result, "mask.png")}?download=true`} download>Mask PNG</a>
        <a href={`${asset(result, "overlay.png")}?download=true`} download>Overlay PNG</a>
        <a href={asset(result, "result.zip")} download>Image result ZIP</a>
      </div>
    </div>
  </section>;
}

function FileThumbnail({ file }: { file: File }) {
  const [source, setSource] = useState("");
  const [broken, setBroken] = useState(false);
  useEffect(() => {
    const url = URL.createObjectURL(file);
    setSource(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return <span className="thumbnail">{source && !broken ?
    <img src={source} alt="" loading="lazy" onError={() => setBroken(true)} /> : <Icon name="image" />}</span>;
}

export default function ScreeningWorkspace({ view, model, ready, refreshing, modelIssue, refresh }: {
  view: View;
  model?: LocalModel;
  ready: boolean;
  refreshing: boolean;
  modelIssue: string;
  refresh: () => Promise<Registry | null>;
}) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [modelUsed, setModelUsed] = useState<LocalModel>();
  const [working, setWorking] = useState(false);
  const [selectedEntry, setSelectedEntry] = useState<number>();
  const [message, setMessage] = useState("");
  const [problem, setProblem] = useState("");
  const [fileWarning, setFileWarning] = useState("");
  const [exporting, setExporting] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [confirmNew, setConfirmNew] = useState(false);
  const running = useRef(false);
  const nextId = useRef(0);
  const picker = useRef<HTMLInputElement>(null);
  const choose = useRef<HTMLButtonElement>(null);
  const dialog = useRef<BatchDialog>(null);
  const ranked = entries.flatMap((entry) => entry.result ? [{ ...entry, result: entry.result }] : [])
    .sort((a, b) => b.result.few_layer_fraction - a.result.few_layer_fraction || a.id - b.id);
  const inspected = ranked.find((entry) => entry.id === selectedEntry) ?? ranked[0];
  const failedEntries = entries.filter((entry) => entry.error);
  const finished = ranked.length + failedEntries.length;
  const started = Boolean(modelUsed);

  useEffect(() => {
    if (confirmNew) dialog.current?.showModal();
    else if (dialog.current?.open) dialog.current.close();
  }, [confirmNew]);

  function addFiles(files: File[]) {
    if (working || started || running.current) return;
    const accepted = files.filter((file) => /\.(png|jpe?g)$/i.test(file.name) && file.size <= 32 * 1024 ** 2 && file.size > 0);
    const remaining = 100 - entries.length;
    const chosen = accepted.slice(0, remaining).map((file) => ({ id: nextId.current++, file }));
    setEntries([...entries, ...chosen]);
    setFileWarning([
      files.length > accepted.length ? `${files.length - accepted.length} skipped. Choose non-empty PNG or JPEG files up to 32 MiB each.` : "",
      accepted.length > remaining ? "This batch is limited to 100 images. Remove an image to make room." : "",
    ].filter(Boolean).join(" "));
  }

  function resetBatch() {
    setConfirmNew(false);
    setEntries([]);
    setModelUsed(undefined);
    setSelectedEntry(undefined);
    setMessage("");
    setProblem("");
    setFileWarning("");
    window.requestAnimationFrame(() => choose.current?.focus());
  }

  async function run(retry: boolean) {
    if (running.current || exporting) return;
    running.current = true;
    setWorking(true);
    setMessage("Checking the segmentation model…");
    setProblem("");
    try {
      const registry = await refresh();
      const modelId = retry ? modelUsed?.model_id : registry?.selected_model_id;
      const chosen = registry?.models.find((candidate) => candidate.model_id === modelId && candidate.available);
      if (!registry?.validation_available || !chosen) {
        setProblem("The model for this analysis is unavailable. Check Analysis settings, then try again.");
        setMessage("");
        return;
      }
      const targets = retry ? failedEntries : entries;
      setModelUsed(chosen);
      for (const [index, entry] of targets.entries()) {
        setMessage(`Analyzing ${index + 1} of ${targets.length}: ${entry.file.name}`);
        const outcome: Entry = { id: entry.id, file: entry.file };
        try {
          const filename = encodeURIComponent(entry.file.name);
          const response = await apiFetch(`/api/screening/${chosen.model_id}?filename=${filename}`, {
            method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: entry.file,
          });
          const payload = await response.json().catch(() => null);
          if (!response.ok || !payload) throw new Error(payload?.message ?? "The image could not be processed.");
          if (payload.model_id !== chosen.model_id) throw new Error("The server returned a different model.");
          outcome.result = payload as Prediction;
        } catch (error) {
          outcome.error = error instanceof Error && !(error instanceof TypeError) ?
            error.message : "Local connection unavailable. Retry this image.";
        }
        setEntries((previous) => previous.map((item) => item.id === entry.id ? outcome : item));
      }
      setMessage(retry ? "Retry complete." : "Analysis complete.");
      if (!retry && currentView() === "analyze") window.location.hash = "results";
    } finally {
      running.current = false;
      setWorking(false);
    }
  }

  async function downloadMasks() {
    setExporting(true);
    setProblem("");
    try {
      const response = await apiFetch("/api/screening/exports/batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ results: ranked.map((entry) => entry.result.result_id) }),
      });
      if (!response.ok) {
        const failure = await response.json().catch(() => null);
        throw new Error(failure?.message ?? "The batch masks could not be downloaded.");
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "graphene-masks.zip";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "The batch masks could not be downloaded.");
    } finally {
      setExporting(false);
    }
  }

  if (view === "models") return null;

  if (view === "analyze") return <div className="intake-grid">
    <section className="panel intake-main" aria-labelledby="add-title">
      <h2 id="add-title">Add microscopy images</h2>
      <div className={`dropzone ${dragging ? "dragging" : ""}`}
        onDragOver={(event) => {
          if (!event.dataTransfer.types.includes("Files")) return;
          event.preventDefault();
          event.dataTransfer.dropEffect = started || working ? "none" : "copy";
          if (!started && !working) setDragging(true);
        }}
        onDragLeave={(event) => {
          if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false);
        }}
        onDrop={(event) => { event.preventDefault(); setDragging(false); addFiles(Array.from(event.dataTransfer.files)); }}>
        <span className="upload-mark"><Icon name="upload" /></span>
        {started ? <>
          <h3>{working ? "Analyzing this batch" : "This batch has been analyzed"}</h3>
          <a className="button button-primary" href="#results">Review results <Icon name="chevron-right" /></a>
        </> : <>
          <h3>Drop your images here</h3>
          <input ref={picker} id="screening-files" type="file" multiple accept=".png,.jpg,.jpeg,image/png,image/jpeg"
            aria-label="Microscopy images" hidden disabled={working} onChange={(event) => {
              addFiles(Array.from(event.currentTarget.files ?? []));
              event.currentTarget.value = "";
            }} />
          <button ref={choose} type="button" className={entries.length ? undefined : "button-primary"} disabled={working}
            onClick={() => picker.current?.click()}>Choose images</button>
        </>}
        <p id="screening-help">PNG or JPEG, up to 100 images per batch.<br />Maximum 8 megapixels and 32 MiB per image.</p>
      </div>
      {fileWarning && <p className="model-error" role="alert">{fileWarning}</p>}
      {problem && <p className="model-error" role="alert">{problem}</p>}
      <div className="intake-model">
        <Icon name="cpu" />
        <div>
          <p><strong>Segmentation model</strong></p>
          <p className="model-note">{modelIssue || (model ? `${model.name} / ${model.version}`
            : refreshing ? "Checking available models…" : "Select a model to start analysis.")}</p>
        </div>
        <a href="#models">{model?.available && !modelIssue ? "Change model" : "Model settings"}</a>
      </div>
    </section>
    <section className="panel batch-queue" aria-labelledby="batch-title">
      <div className="queue-heading"><h2 id="batch-title">Image queue</h2><span>{entries.length} {entries.length === 1 ? "image" : "images"}</span></div>
      <div className="queue-actions">
        {started ? <button type="button" disabled={working || exporting} onClick={() => setConfirmNew(true)}>Start new batch</button> :
          <button className="button-primary" type="button" disabled={!ready || !entries.length || working || !model?.available}
            onClick={() => void run(false)}><Icon name="play" /> Find few-layer graphene</button>}
        <div className="batch-progress" role="status">
          {message && <p>{message}</p>}
          {working && <progress aria-label="Images processed" value={finished} max={entries.length || 1} />}
        </div>
      </div>
      {entries.length ? <ol className="queue-list">{entries.map((entry) => <li key={entry.id}>
        <FileThumbnail file={entry.file} />
        <span className="queue-name" title={entry.file.name}>{entry.file.name}</span>
        {started ? <span className={entry.error ? "model-error" : "model-note"}>{entry.result ? "Analyzed" : entry.error ? "Failed" : "Queued"}</span> :
          <button className="icon-button" type="button" disabled={working} aria-label={`Remove ${entry.file.name}`}
            onClick={() => setEntries(entries.filter((item) => item.id !== entry.id))}><Icon name="x" /></button>}
      </li>)}</ol> : <div className="queue-empty">
        <Icon name="image" /><h3>No images in this batch</h3><p>Start with a single field of view or add a batch to compare predicted few-layer coverage.</p>
      </div>}
    </section>
    <dialog ref={dialog} className="new-batch-dialog" aria-labelledby="new-batch-title" onCancel={() => setConfirmNew(false)}>
      <h2 id="new-batch-title">Start a new batch?</h2>
      <p>This clears the current queue and ranking from this page. Download any results you want to keep at hand.</p>
      <div className="dialog-actions">
        <button type="button" autoFocus onClick={() => setConfirmNew(false)}>Keep current batch</button>
        <button className="button-primary" type="button" onClick={resetBatch}>Start new batch</button>
      </div>
    </dialog>
  </div>;

  return <div className="results-workspace">
    {started || working ? <div className="batch-summary">
      <div>
        <p role="status"><strong>{ranked.length} of {entries.length}</strong> images analyzed{failedEntries.length ? ` / ${failedEntries.length} failed` : ""}</p>
        <p className="model-note">{working ? message : "Coverage is predicted few-layer pixels divided by all pixels in the image."}</p>
        {working && <progress aria-label="Images processed" value={finished} max={entries.length || 1} />}
      </div>
      {ranked.length > 0 && <div className="batch-exports">
        <button type="button" disabled={working || exporting} onClick={() => exportRanking(ranked.map((entry) => entry.result))}>
          <Icon name="download" /> Ranking CSV</button>
        <button type="button" disabled={working || exporting} onClick={() => void downloadMasks()}>
          <Icon name="download" /> {exporting ? "Preparing ZIP…" : "Masks ZIP"}</button>
      </div>}
    </div> : <section className="panel results-empty">
      <span className="upload-mark"><Icon name="land-plot" /></span>
      <h2>No results yet</h2><p>Analyze at least one micrograph to see its coverage and segmentation.</p>
      <a className="button button-primary" href="#analyze">Analyze images</a>
    </section>}
    {problem && <p className="model-error" role="alert">{problem}</p>}
    {failedEntries.length > 0 && <details className="failure-panel">
      <summary>{failedEntries.length} {failedEntries.length === 1 ? "image needs" : "images need"} attention</summary>
      <ul>{failedEntries.map((entry) => <li key={entry.id}><strong>{entry.file.name}</strong><span>{entry.error}</span></li>)}</ul>
      <button type="button" disabled={working || exporting} onClick={() => void run(true)}>Retry failed images</button>
      <p className="model-note">Retries use the model from this batch. Completed results are kept.</p>
    </details>}
    {started && !working && !ranked.length && <p>No images were analyzed. Check the file errors above or <a href="#analyze">start a new batch</a>.</p>}
    {modelUsed && model?.model_id && modelUsed.model_id !== model.model_id &&
      <p className="model-note">This batch used {modelUsed.name} ({modelUsed.version}). The new selection applies to the next batch.</p>}
    {inspected && <div className="screening-results">
      <section className="panel ranking-panel" aria-labelledby="ranking-title">
        <div className="ranking-heading"><h2 id="ranking-title">Few-layer ranking</h2><p>Highest predicted coverage first</p></div>
        <ol className="screening-ranking">
          {ranked.map(({ id, result }, index) => <li key={id}>
            <button type="button" className="rank-button" aria-pressed={inspected.id === id}
              onClick={() => setSelectedEntry(id)}>
              <span className="rank-number" aria-hidden="true">{index + 1}</span>
              <span className="thumbnail"><img src={asset(result, "original.png")} alt="" loading="lazy"
                onError={(event) => { event.currentTarget.hidden = true; }} /></span>
              <span className="rank-name" title={result.filename}>{result.filename}</span>
              <strong>{percent(result.few_layer_fraction)}</strong>
            </button>
          </li>)}
        </ol>
      </section>
      <Preview result={inspected.result} />
    </div>}
  </div>;
}
