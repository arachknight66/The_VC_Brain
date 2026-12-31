"""Bounded renderers for private investment committee packages."""
from __future__ import annotations

import html
import io
import json
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any


def _plain(value: Any) -> str:
    if value is None:
        return "Not available"
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(f"- {item}" for item in value) if value else "Not available"
    if isinstance(value, dict):
        return "\n\n".join(
            f"**{key.replace('_', ' ').title()}**\n\n{_plain(item)}" if isinstance(item, (list, tuple))
            else f"- **{key.replace('_', ' ').title()}:** {item}"
            for key, item in value.items()
        )
    return str(value)


def build_ic_markdown(
    *,
    company_name: str,
    evaluation: dict[str, Any],
    claims: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    generated_at: datetime | None = None,
) -> str:
    """Build a traceable package from the stored version and normalized ledger."""
    result = evaluation.get("result") or {}
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except json.JSONDecodeError:
            result = {}
    if not isinstance(result, dict):
        result = {}
    metadata = result.get("run_metadata") if isinstance(result.get("run_metadata"), dict) else {}
    memo = result.get("memo") if isinstance(result.get("memo"), dict) else {}
    adversarial = result.get("adversarial_view") or "Unavailable for this evaluation."
    timestamp = generated_at or datetime.now(timezone.utc)
    lines = [
        f"# {company_name} — IC diligence package",
        "",
        f"Generated: {timestamp.astimezone(timezone.utc).isoformat()}",
        f"Evaluation: `{evaluation.get('evaluation_id', 'unknown')}` · run {evaluation.get('run_number', '—')}",
        f"Status: {evaluation.get('status', 'unknown')}",
        f"Model: {metadata.get('model_version') or evaluation.get('model_version') or 'unknown'}",
        f"Prompt version: {metadata.get('prompt_version') or evaluation.get('prompt_version') or 'unknown'}",
        f"Scoring formula: {metadata.get('score_formula_version') or evaluation.get('score_formula_version') or 'unknown'}",
        "",
        "## Investment memo",
        "",
    ]
    if memo:
        for key, value in memo.items():
            lines.extend([f"### {str(key).replace('_', ' ').title()}", "", _plain(value), ""])
    else:
        lines.extend(["No memo was produced for this evaluation.", ""])

    lines.extend(["## Adversarial review", "", "```json", json.dumps(adversarial, ensure_ascii=False, indent=2)[:30000], "```", ""])
    lines.extend(["## Claim ledger", ""])
    if not claims:
        lines.extend(["No normalized claims were stored for this run.", ""])
    for claim in claims[:200]:
        lines.extend([
            f"### {claim.get('claim_text', 'Untitled claim')}",
            "",
            f"- Verification: **{claim.get('status', 'unverified')}**",
            f"- Provenance: {claim.get('source_kind', 'inference')}",
            f"- Model opinion confidence: {claim.get('confidence') if claim.get('confidence') is not None else 'unavailable'}",
        ])
        references = claim.get("evidence") or []
        if references:
            lines.append("- Supporting evidence:")
            for reference in references[:10]:
                citation_id = reference.get("evidence_id", "unknown")
                source = reference.get("source_name") or "Source"
                observed = reference.get("observed_at") or "date unavailable"
                excerpt = reference.get("supporting_excerpt") or reference.get("excerpt") or "No excerpt stored."
                lines.append(f"  - `{citation_id}` · {source} · observed {observed}")
                lines.append(f"    > {excerpt.replace(chr(10), ' ')}")
                source_url = reference.get("source_url")
                if source_url:
                    lines.append(f"    > Source: {source_url}")
        else:
            lines.append("- Supporting evidence: none stored")
        lines.append("")

    lines.extend(["## Evidence register", ""])
    if not evidence:
        lines.extend(["No retrieved evidence was stored for this run.", ""])
    for item in evidence[:500]:
        lines.append(f"- `{item.get('evidence_id', 'unknown')}` · {item.get('source_name') or 'Source'} · {item.get('provenance', 'unknown')} · {item.get('observed_at', 'date unavailable')}")
        lines.append(f"  - {item.get('excerpt') or 'No excerpt stored.'}")
        if item.get("source_url"):
            lines.append(f"  - Source: {item['source_url']}")

    lines.extend(["", "## Recorded IC decisions", ""])
    if decisions:
        for decision in decisions[:100]:
            lines.extend([
                f"- **{decision.get('outcome', 'unknown')}** · {decision.get('decided_at', 'date unavailable')} · {decision.get('decided_by', 'unknown author')}",
                f"  - {decision.get('rationale', '')}",
            ])
    else:
        lines.append("No human IC decision is recorded for this company and evaluation.")
    lines.extend([
        "",
        "---",
        "This package is research support, not an investment recommendation. Claims, evidence coverage, dates, and human decisions are preserved separately.",
        "",
    ])
    return "\n".join(lines)


def build_ic_pdf(markdown: str) -> bytes:
    """Render bounded Markdown as a simple, paginated PDF using ReportLab."""
    if len(markdown.encode("utf-8")) > 1_500_000:
        raise ValueError("IC package exceeds the PDF rendering limit")
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_LEFT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    except ImportError as exc:
        raise RuntimeError("PDF export requires reportlab") from exc

    def pdf_safe(value: str) -> str:
        # The default built-in PDF font is WinAnsi. Markdown remains the
        # lossless export for names and scripts outside that character set.
        return unicodedata.normalize("NFKD", value).encode("cp1252", "replace").decode("cp1252")

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="VCBTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=20, leading=24, textColor=colors.HexColor("#27321B"), spaceAfter=8))
    styles.add(ParagraphStyle(name="VCBHeading", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=colors.HexColor("#27321B"), spaceBefore=10, spaceAfter=5, keepWithNext=True))
    styles.add(ParagraphStyle(name="VCBSubheading", parent=styles["Heading3"], fontName="Helvetica-Bold", fontSize=10, leading=13, textColor=colors.HexColor("#4F622D"), spaceBefore=7, spaceAfter=3, keepWithNext=True))
    styles.add(ParagraphStyle(name="VCBBody", parent=styles["BodyText"], fontName="Helvetica", fontSize=8.5, leading=12, alignment=TA_LEFT, spaceAfter=3, splitLongWords=True))
    styles.add(ParagraphStyle(name="VCBQuote", parent=styles["BodyText"], fontName="Helvetica-Oblique", fontSize=8, leading=11, leftIndent=12, textColor=colors.HexColor("#4D5360"), spaceAfter=3))

    output = io.BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, rightMargin=17 * mm, leftMargin=17 * mm, topMargin=17 * mm, bottomMargin=17 * mm, title="VC Brain IC Diligence Package", author="The VC Brain")
    story = []
    in_code = False
    for raw_line in markdown.splitlines():
        line = pdf_safe(raw_line)
        if line.startswith("```"):
            in_code = not in_code
            continue
        if not line.strip():
            story.append(Spacer(1, 3))
        elif line.startswith("# "):
            story.append(Paragraph(html.escape(line[2:]), styles["VCBTitle"]))
        elif line.startswith("## "):
            story.append(Paragraph(html.escape(line[3:]), styles["VCBHeading"]))
        elif line.startswith("### "):
            story.append(Paragraph(html.escape(line[4:]), styles["VCBSubheading"]))
        else:
            if line.startswith("- "):
                line = "• " + line[2:]
            elif line.startswith("  - "):
                line = "  • " + line[4:]
            elif line.startswith("> "):
                line = line[2:]
            line = re.sub(r"`([^`]+)`", r"\1", line)
            line = line.replace("**", "")
            paragraph_style = styles["VCBQuote"] if raw_line.startswith("  >") else styles["VCBBody"]
            story.append(Paragraph(html.escape(line), paragraph_style))
    doc.build(story)
    return output.getvalue()
