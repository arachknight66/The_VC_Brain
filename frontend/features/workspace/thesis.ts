export const STAGE_OPTIONS = ["Pre-seed", "Seed", "Series A", "Series B+"];
export const SECTOR_OPTIONS = ["AI & Infra", "Developer Tools", "Climate & Energy", "FinTech", "Enterprise SaaS", "Bio & Health"];
export const THESIS_MAX_LENGTH = 500;

export type FundThesis = { stages: string[]; sectors: string[]; notes: string };

/** The API reads the "Stages:" and "Sectors:" lists back to screen companies. */
export function formatThesis({ stages, sectors, notes }: FundThesis): string {
  const parts: string[] = [];
  if (stages.length > 0) parts.push(`Stages: ${stages.join(", ")}`);
  if (sectors.length > 0) parts.push(`Sectors: ${sectors.join(", ")}`);
  if (notes.trim()) parts.push(notes.trim());
  return parts.join(" · ").slice(0, THESIS_MAX_LENGTH);
}

export function parseThesis(summary: string): FundThesis {
  const thesis: FundThesis = { stages: [], sectors: [], notes: "" };
  const notes: string[] = [];
  for (const part of summary.split(" · ")) {
    const [, label, list] = /^(Stages|Sectors): (.*)$/.exec(part) ?? [];
    const options = label === "Stages" ? STAGE_OPTIONS : SECTOR_OPTIONS;
    const values = list?.split(", ") ?? [];
    if (label && values.every((value) => options.includes(value))) {
      thesis[label === "Stages" ? "stages" : "sectors"] = values;
    } else if (part) notes.push(part);
  }
  thesis.notes = notes.join(" · ");
  return thesis;
}
