"use client";

import { Rows3 } from "lucide-react";

export function DensityToggle({ density, onToggle }: { density: "comfortable" | "compact"; onToggle: () => void }) {
  return <button type="button" className="icon-button density-toggle" onClick={onToggle} aria-label={`Switch to ${density === "comfortable" ? "compact" : "comfortable"} density`} aria-pressed={density === "compact"} title={`Switch to ${density === "comfortable" ? "compact" : "comfortable"} density`}><Rows3 size={16} /></button>;
}
