import { ArrowUpRightFromSquare } from "lucide-react";

export type WatchlistSource = { title: string; url: string; excerpt: string };
export type WatchlistSourceUpdate = { url: string; previous_title: string; title: string; previous_excerpt: string; excerpt: string };
export type WatchlistChangeData = {
  kind?: string;
  interpretation?: string;
  previous_status?: string;
  status?: string;
  previous_source_count?: number;
  source_count?: number;
  new_sources?: WatchlistSource[];
  removed_sources?: WatchlistSource[];
  updated_sources?: WatchlistSourceUpdate[];
};

type SafeHref = (value: string | null | undefined) => string | null;

export function WatchlistChange({ change, safeHref }: { change: WatchlistChangeData; safeHref: SafeHref }) {
  if (!change?.interpretation) return null;
  const title = change.kind === "source_unavailable" ? "Check unavailable"
    : change.kind === "source_recovered" ? "Check recovered"
      : change.kind === "baseline" ? "First indexed-source snapshot"
        : change.kind === "no_new_sources" ? "No source additions or disappearances"
          : change.kind === "new_indexed_sources" ? "New indexed sources observed"
            : change.kind === "indexed_source_content_changed" ? "Indexed source text changed"
              : "Search results changed";
  const renderSources = (label: string, sources: WatchlistSource[] | undefined) => {
    if (!sources?.length) return null;
    return <div className="watchlist-change-group"><strong>{label}</strong><ul>{sources.map((source) => {
      const href = safeHref(source.url);
      return <li key={source.url}>{href ? <a className="watchlist-result" href={href} target="_blank" rel="noreferrer">{source.title}<ArrowUpRightFromSquare size={11} /></a> : <span>{source.title}</span>}{source.excerpt && <small>{source.excerpt}</small>}</li>;
    })}</ul></div>;
  };
  const renderUpdatedSources = (sources: WatchlistSourceUpdate[] | undefined) => {
    if (!sources?.length) return null;
    return <div className="watchlist-change-group"><strong>Existing source snapshots with changed title or excerpt</strong><ul>{sources.map((source) => {
      const href = safeHref(source.url);
      return <li key={source.url}>
        {href ? <a className="watchlist-result" href={href} target="_blank" rel="noreferrer">Review original source <ArrowUpRightFromSquare size={11} /></a> : <span>Source URL unavailable</span>}
        <details className="watchlist-snippet-comparison"><summary>Compare previous and current snapshot</summary>
          <small><strong>Previous title:</strong> {source.previous_title}</small>
          {source.previous_excerpt && <small><strong>Previous excerpt:</strong> {source.previous_excerpt}</small>}
          <small><strong>Current title:</strong> {source.title}</small>
          {source.excerpt && <small><strong>Current excerpt:</strong> {source.excerpt}</small>}
        </details>
      </li>;
    })}</ul></div>;
  };
  return <div className="watchlist-change" role="group" aria-label="Monitoring change">
    <strong>{title}{Number.isInteger(change.previous_source_count) && Number.isInteger(change.source_count) ? ` · ${change.previous_source_count} → ${change.source_count} indexed sources` : ""}</strong>
    <small>{change.interpretation}</small>
    {renderSources("Newly returned by search", change.new_sources)}
    {renderSources("No longer returned by search", change.removed_sources)}
    {renderUpdatedSources(change.updated_sources)}
  </div>;
}
