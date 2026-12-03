-- Store explainable indexed-source changes alongside each watchlist snapshot.
ALTER TABLE vc_watchlist_observations
    ADD COLUMN IF NOT EXISTS change_summary jsonb NOT NULL DEFAULT '{}'::jsonb;
