import { useCallback, useEffect, useRef, useState } from "react";
import { API_BASE_URL } from "./api";
import ModelWorkspace from "./ModelWorkspace";

import { Icon } from "./WorkspaceIcon";
import { Connection, currentView, View } from "./workspaceNavigation";

const pages = {
  analyze: { title: "Analyze images", icon: "image" },
  results: { title: "Review results", icon: "land-plot" },
  models: { title: "Analysis settings", icon: "sliders-horizontal" },
} as const;

export default function App() {
  const [view, setView] = useState(currentView);
  const [connection, setConnection] = useState<Connection>("checking");
  const request = useRef<AbortController | null>(null);
  const main = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const focusHeading = useRef(false);

  const checkConnection = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setConnection("checking");
    const timeout = window.setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(`${API_BASE_URL}/health`, {
        signal: controller.signal, cache: "no-store",
      });
      if (!response.ok) throw new Error("Workspace unavailable");
      const health = await response.json();
      if (health.status !== "ok" || health.runtime !== "local" || !health.storage_ready) {
        throw new Error("Workspace not ready");
      }
      if (request.current === controller) setConnection("ready");
    } catch {
      if (request.current === controller) setConnection("error");
    } finally {
      window.clearTimeout(timeout);
    }
  }, []);

  useEffect(() => {
    void checkConnection();
    return () => {
      request.current?.abort();
      request.current = null;
    };
  }, [checkConnection]);

  useEffect(() => {
    const navigate = () => {
      const next = currentView();
      if (next === view) return;
      focusHeading.current = true;
      setView(next);
    };
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, [view]);

  useEffect(() => {
    document.title = `${pages[view].title} | Graphene Workspace`;
    if (focusHeading.current) {
      window.scrollTo(0, 0);
      heading.current?.focus({ preventScroll: true });
      focusHeading.current = false;
    }
  }, [view]);

  const connectionLabel = {
    ready: "Connected locally",
    error: "Connection unavailable",
    checking: "Connecting to local server",
  }[connection];

  return (
    <div className="workspace-shell">
      <a className="skip-link" href="#main" onClick={(event) => {
        event.preventDefault();
        main.current?.focus();
      }}>Skip to workspace</a>
      <header className="workspace-header">
        <div className="header-inner">
          <a className="wordmark" href="#analyze"><Icon name="crosshair" /> <span>Graphene <strong>Workspace</strong></span></a>
          <nav className="workspace-nav" aria-label="Main navigation">
            {(Object.keys(pages) as View[]).map((page) => (
              <a key={page} href={`#${page}`} aria-current={view === page ? "page" : undefined}>
                <Icon name={pages[page].icon} /><span>{pages[page].title}</span>
              </a>
            ))}
          </nav>
          <div className={`connection-state ${connection}`} role="status">
            <span className="status-dot" aria-hidden="true" />{connectionLabel}
          </div>
        </div>
      </header>
      <main id="main" ref={main} className={`workspace-main view-${view}`} tabIndex={-1}>
        <div className="page-heading">
          <h1 ref={heading} tabIndex={-1}>{pages[view].title}</h1>
          <p>{{
            analyze: "Screen optical micrographs for few-layer graphene.",
            results: "Compare predicted coverage and inspect the segmentation in each image.",
            models: "Choose the segmentation model and check the local server.",
          }[view]}</p>
        </div>
        {connection === "error" && view !== "models" && (
          <div className="notice notice-error" role="alert">
            <p>Start the local server to analyze images and load saved previews.</p>
            <button type="button" onClick={() => void checkConnection()}>Check connection</button>
          </div>
        )}
        <ModelWorkspace view={view} connection={connection} checkConnection={checkConnection} />
      </main>
    </div>
  );
}
