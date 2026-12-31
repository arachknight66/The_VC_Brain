import assert from "node:assert/strict";
import test from "node:test";

import { initialMemoMarkdown } from "../features/workspace/types.ts";

test("turns lists and named lists in a memo into Markdown, never JSON", () => {
  const markdown = initialMemoMarkdown({
    result: { memo: { company_snapshot: "Snapshot.", investment_hypotheses: ["First", "Second"], swot: { threats: ["The deck disagrees with itself"] } } },
  });
  assert.equal(markdown, "## Company Snapshot\n\nSnapshot.\n\n## Investment Hypotheses\n\n- First\n- Second\n\n## Swot\n\n### Threats\n\n- The deck disagrees with itself");
});
