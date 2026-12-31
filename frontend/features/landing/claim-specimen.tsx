"use client";

import { useState } from "react";
import { SPECIMEN_CLAIMS } from "./landing-data";
import styles from "./landing-page.module.css";

/** Choose a claim; the deck turns to its page and marks the passage it rests on. */
export function ClaimSpecimen() {
  const [activeId, setActiveId] = useState(SPECIMEN_CLAIMS[0].id);
  const active = SPECIMEN_CLAIMS.find((item) => item.id === activeId) ?? SPECIMEN_CLAIMS[0];

  return (
    <figure className={styles.specimen}>
      <div className={styles.specimenBody}>
        <div className={styles.claims} role="group" aria-label="Claims found in the deck">
          <p className={styles.specimenLabel}>Helios Grid Systems: 2 claims</p>
          {SPECIMEN_CLAIMS.map((item) => {
            const selected = item.id === active.id;
            return (
              <div key={item.id} className={styles.claim} data-active={selected || undefined}>
                <button type="button" aria-pressed={selected} aria-controls="specimen-page" onClick={() => setActiveId(item.id)}>
                  <span className={`status-tag ${item.tone}`}>{item.finding}</span>
                  <strong>{item.claim}</strong>
                </button>
                {selected && (
                  <dl>
                    <div><dt>Says so</dt><dd>Deck, page {item.page}</dd></div>
                    <div><dt>Checked</dt><dd>{item.checked}</dd></div>
                    <div><dt>{item.tone === "good" ? "Result" : "Next"}</dt><dd>{item.next}</dd></div>
                  </dl>
                )}
              </div>
            );
          })}
        </div>
        <div className={styles.deck} id="specimen-page" aria-live="polite">
          <div className={styles.page} key={active.id}>
            <h2>{active.pageTitle}</h2>
            <p className="source-quote">
              {active.passage.before}<span className={styles.drawn}>{active.passage.marked}</span>{active.passage.after}
            </p>
            <dl className={styles.figure}>
              {active.figure.map((item) => <div key={item.label}><dt>{item.label}</dt><dd>{item.value}</dd></div>)}
            </dl>
            <span className={styles.pageNumber}>{active.page}</span>
          </div>
        </div>
      </div>
      <figcaption>Illustrative dossier · not live research. Helios is an invented company.</figcaption>
    </figure>
  );
}
