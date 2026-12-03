"use client";

import { useCallback, useEffect, useState } from "react";
import { ArrowUpRightFromSquare, FileSearch } from "lucide-react";
import styles from "./artifact-review.module.css";

export type ReviewArtifact = {
  artifact_id: string;
  filename: string;
  page_count: number;
};

type ArtifactPage = { page_number: number; text: string; extraction_method?: string };
type ArtifactResponse = { pages?: ArtifactPage[]; download_url?: string };

async function readArtifactResponse(response: Response): Promise<ArtifactResponse> {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    const message = typeof detail === "string" ? detail : detail?.message || data.error || `Request failed (${response.status})`;
    if ((data.error === "organization_deletion_pending" || detail?.code === "organization_deletion_pending") && typeof window !== "undefined") {
      const requestUrl = new URL(response.url || window.location.href, window.location.href);
      const organizationId = requestUrl.searchParams.get("organizationId");
      if (organizationId) window.dispatchEvent(new CustomEvent("vc-brain:organization-deletion-pending", { detail: { organizationId } }));
    }
    throw Object.assign(new Error(message), { status: response.status, detail, code: data.error || detail?.code });
  }
  return data;
}

export function ArtifactReview({ artifact, organizationId, focusRequest }: {
  artifact: ReviewArtifact;
  organizationId: string;
  focusRequest?: { page: number; nonce: number };
}) {
  const [pages, setPages] = useState<ArtifactPage[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [linkError, setLinkError] = useState("");
  const [downloadUrl, setDownloadUrl] = useState("");
  const [linkBusy, setLinkBusy] = useState(false);
  const focusPage = focusRequest?.page;
  const focusNonce = focusRequest?.nonce;
  const [selectedPage, setSelectedPage] = useState(focusPage ?? 1);
  const fetchPages = useCallback(async () => readArtifactResponse(await fetch(
    `/api/vc/api/v1/artifacts/${encodeURIComponent(artifact.artifact_id)}/pages?organizationId=${encodeURIComponent(organizationId)}`,
    { cache: "no-store" },
  )), [artifact.artifact_id, organizationId]);

  const load = async () => {
    setBusy(true);
    setError("");
    try {
      const data = await fetchPages();
      setPages(data.pages ?? []);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Page text could not be loaded.");
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    let active = true;
    void fetchPages().then((data) => { if (active) setPages(data.pages ?? []); })
      .catch((reason) => { if (active) setError(reason instanceof Error ? reason.message : "Page text could not be loaded."); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [fetchPages]);

  useEffect(() => {
    if (focusNonce == null) return;
    document.getElementById(`artifact-${artifact.artifact_id}`)?.scrollIntoView({
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      block: "center",
    });
  }, [artifact.artifact_id, focusPage, focusNonce]);

  const createSecureLink = async () => {
    setLinkError("");
    setLinkBusy(true);
    try {
      const data = await readArtifactResponse(await fetch(
        `/api/vc/api/v1/artifacts/${encodeURIComponent(artifact.artifact_id)}/download?organizationId=${encodeURIComponent(organizationId)}`,
        { cache: "no-store" },
      ));
      if (!data.download_url) throw new Error("The private deck link was not returned. Retry to create a fresh link.");
      setDownloadUrl(data.download_url);
    } catch (reason) {
      setLinkError(reason instanceof Error ? reason.message : "The secure deck link could not be created.");
    } finally {
      setLinkBusy(false);
    }
  };

  const page = pages.find((item) => item.page_number === selectedPage);
  const pageFragment = `#page=${Math.max(1, Math.trunc(selectedPage))}`;
  const pageUrl = downloadUrl ? `${downloadUrl}${pageFragment}` : "";

  return <section id={`artifact-${artifact.artifact_id}`} className={styles.artifactReview} aria-label={`Deck evidence for ${artifact.filename}`}>
    <header className={styles.artifactHeader}>
      <div className={styles.artifactHeading}><strong><FileSearch size={15} /> {artifact.filename}</strong><small>{artifact.page_count} page{artifact.page_count === 1 ? "" : "s"} · private deck</small></div>
      <div className={styles.artifactActions}>
        {downloadUrl && <a className="secondary-button" href={pageUrl} target="_blank" rel="noreferrer">Open page {selectedPage} in new tab <ArrowUpRightFromSquare size={13} /></a>}
        <button className="secondary-button" type="button" onClick={() => void createSecureLink()} disabled={linkBusy}>{linkBusy ? "Refreshing secure link…" : downloadUrl ? "Refresh secure link" : "Create secure link"}</button>
      </div>
    </header>
    {error && <p className="intake-error" role="alert">{error} <button type="button" className="text-button" onClick={() => void load()}>Retry</button></p>}
    {linkError && <p className="intake-error" role="alert">{linkError} <button type="button" className="text-button" onClick={() => void createSecureLink()}>Retry secure link</button></p>}
    {busy ? <p role="status">Loading page text…</p> : pages.length > 0 ? <div className={styles.artifactSplitView}>
      <nav aria-label="Deck pages">{pages.map((item) => <button className={styles.pageButton} type="button" key={item.page_number} aria-current={selectedPage === item.page_number ? "page" : undefined} onClick={() => setSelectedPage(item.page_number)}>
        Page {item.page_number}{item.extraction_method === "ocr" ? " · OCR" : item.extraction_method === "ocr_unavailable" ? " · OCR unavailable" : item.extraction_method === "image_unreadable" ? " · image text unavailable" : item.extraction_method === "ocr_skipped_limit" ? " · OCR limit" : ""}
      </button>)}</nav>
      <div className={styles.pagePanes}>
        <section className={styles.originalPane} aria-label={`Original deck page ${selectedPage}`}>
          <header><strong>Original · page {selectedPage}</strong>{downloadUrl && <a href={pageUrl} target="_blank" rel="noreferrer">Open in new tab <ArrowUpRightFromSquare size={12} /></a>}</header>
          {downloadUrl ? <iframe key={pageUrl} title={`Original PDF, page ${selectedPage}`} src={pageUrl} /> : <div className={styles.previewEmpty}><p>Load the private original to compare this page with its extracted evidence.</p><button className="secondary-button" type="button" onClick={() => void createSecureLink()} disabled={linkBusy}>{linkBusy ? "Creating secure link…" : `Load original page ${selectedPage}`}</button></div>}
        </section>
        <article className={styles.extractedPane}>
          <span>Page {selectedPage} · {page?.extraction_method === "ocr" ? "OCR text, verify against original" : page?.extraction_method === "ocr_unavailable" ? "OCR unavailable; original still preserved" : "extracted text"}</span>
          <pre>{page?.text || "No selectable text was found on this page. Review the original deck or upload an accessible text export."}</pre>
        </article>
      </div>
    </div> : !error && <p className={styles.artifactEmpty}>No page text was retained for this artifact.</p>}
  </section>;
}
