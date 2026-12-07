export type View = "analyze" | "results" | "models";
export type Connection = "checking" | "ready" | "error";

export function currentView(): View {
  if (window.location.hash === "#models") return "models";
  if (window.location.hash === "#results") return "results";
  return "analyze";
}
