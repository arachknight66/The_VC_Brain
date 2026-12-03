"use client";

import { useEffect, useState } from "react";
import { Moon, Rows3, Sun } from "lucide-react";

export function ThemeToggle() {
  const [dark, setDark] = useState(false);
  useEffect(() => {
    const saved = localStorage.getItem("vc-brain-theme");
    const initial = saved === "dark" || (saved !== "light" && window.matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.dataset.theme = initial ? "dark" : "light";
    document.documentElement.style.colorScheme = initial ? "dark" : "light";
    const frame = window.requestAnimationFrame(() => setDark(initial));
    return () => window.cancelAnimationFrame(frame);
  }, []);
  const toggle = () => {
    const next = !dark;
    setDark(next);
    localStorage.setItem("vc-brain-theme", next ? "dark" : "light");
    document.documentElement.dataset.theme = next ? "dark" : "light";
    document.documentElement.style.colorScheme = next ? "dark" : "light";
  };
  return <button type="button" className="icon-button theme-toggle" onClick={toggle} aria-label={`Switch to ${dark ? "light" : "dark"} theme`} aria-pressed={dark} title={`Switch to ${dark ? "light" : "dark"} theme`}>{dark ? <Sun size={16} /> : <Moon size={16} />}</button>;
}

export function DensityToggle({ density, onToggle }: { density: "comfortable" | "compact"; onToggle: () => void }) {
  return <button type="button" className="icon-button density-toggle" onClick={onToggle} aria-label={`Switch to ${density === "comfortable" ? "compact" : "comfortable"} density`} aria-pressed={density === "compact"} title={`Switch to ${density === "comfortable" ? "compact" : "comfortable"} density`}><Rows3 size={16} /></button>;
}
