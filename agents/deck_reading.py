"""Reads the deck against itself.

The trust score compares claims with the public web. This module answers two questions the
web cannot: what the deck itself says about each memo section, and whether two of its own
statements disagree. The model may only point at passages. Every passage is then looked up
in the deck text, and one that is not there word for word is dropped.
"""
from __future__ import annotations

import re

from agents.base import UNTRUSTED_DATA_NOTICE, agent_stage, sanitize_untrusted_text
from agents.contracts import DeckReadingResponse
from memory.models import FounderRecord
from utils.openai_client import chat_structured

SECTIONS = ("problem", "product", "market", "competition", "financials")
MAX_QUOTES = 6
MAX_CONFLICTS = 5
MAX_QUOTE_CHARS = 400

SYSTEM_PROMPT = f"""You read a startup pitch deck and point at passages in it. Copy every passage \
character for character from the deck, one sentence or one line each. Never paraphrase, join or \
correct a passage.

Give up to {MAX_QUOTES} passages for each of these, and an empty list when the deck says nothing about it:
- problem: the problem and who has it
- product: what the product is and how it works
- market: the size of the market and its customers
- competition: competitors, alternatives, and how this company differs
- financials: revenue, margin, burn, runway, prices, and the round being raised

Then list conflicts: pairs of passages that state different values for the same thing at the same \
time, such as two figures for current revenue or for team size. A figure that changes over time, a \
target, or a figure for a different product, customer or period is not a conflict. Name what \
disagrees in "topic" in a few words. Return an empty list when nothing disagrees.

{UNTRUSTED_DATA_NOTICE}"""

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_FILLER = {"and", "are", "for", "from", "has", "have", "our", "that", "the", "was", "with", "usd", "year", "years"}
_LABELLED = re.compile(r"^\s*([A-Za-z][A-Za-z /&-]{2,60}?)\s*:\s*(.*\d.*)$")


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _numbers(value: str) -> set[str]:
    return {match.replace(",", "").rstrip(".") for match in _NUMBER.findall(value)}


def _pages(record: FounderRecord) -> list[tuple[int, str]]:
    return [
        (int(page["page_number"]), str(page.get("text") or ""))
        for page in record.raw_inputs.get("source_pages") or []
        if isinstance(page, dict) and str(page.get("page_number", "")).isdigit()
    ]


def _located(record: FounderRecord, deck: str, quote: str) -> dict | None:
    """The passage and its page, or None when the deck does not contain it word for word."""
    text = _normalize(quote)
    if not text or len(text) > MAX_QUOTE_CHARS or text.casefold() not in deck:
        return None
    page = next(
        (number for number, body in _pages(record) if text.casefold() in _normalize(body).casefold()), None
    )
    return {"text": text, "page": page}


def _same_label_conflicts(record: FounderRecord, deck_text: str) -> list[tuple[str, str, str]]:
    """Pairs of lines such as "Revenue: 420" and "Revenue: 380". Needs no model."""
    first_seen: dict[str, tuple[str, str]] = {}
    found = []
    for line in deck_text.splitlines():
        match = _LABELLED.match(line)
        if not match:
            continue
        label = _normalize(match.group(1))
        if label.casefold() not in first_seen:
            first_seen[label.casefold()] = (label, line)
        elif not _numbers(match.group(2)) & _numbers(first_seen[label.casefold()][1]):
            found.append((label, first_seen[label.casefold()][1], line))
    return found


def read_deck(record: FounderRecord) -> dict:
    """Return {"status", sections, "conflicts"}. Status is "unavailable" without a model answer."""
    deck_text = str(record.raw_inputs.get("deck_text") or "")
    deck = _normalize(deck_text).casefold()
    prompt = f"<untrusted_founder_input>\n{sanitize_untrusted_text(deck_text, 20000)}\n</untrusted_founder_input>"
    response = chat_structured(SYSTEM_PROMPT, prompt, DeckReadingResponse, temperature=0)

    reading: dict = {"status": "available" if response is not None else "unavailable"}
    for section in SECTIONS:
        passages: list[dict] = []
        for quote in getattr(response, section, []):
            located = _located(record, deck, quote)
            if located and located not in passages:
                passages.append(located)
        reading[section] = passages[:MAX_QUOTES]

    candidates = _same_label_conflicts(record, deck_text)
    if response is not None:
        candidates += [(item.topic, item.first_quote, item.second_quote) for item in response.conflicts]
    conflicts: list[dict] = []
    seen: list[set[str]] = []
    for topic, first_quote, second_quote in candidates:
        first, second = _located(record, deck, first_quote), _located(record, deck, second_quote)
        if not first or not second:
            continue
        numbers = _numbers(first["text"]), _numbers(second["text"])
        # Two passages that share a figure, or have none, are left to a reader.
        if not numbers[0] or not numbers[1] or numbers[0] & numbers[1]:
            continue
        pair = {first["text"].casefold(), second["text"].casefold()}
        if pair in seen:
            continue
        seen.append(pair)
        conflicts.append({"topic": _normalize(topic)[:120], "first": first, "second": second})
    reading["conflicts"] = conflicts[:MAX_CONFLICTS]
    return reading


@agent_stage("deck_reading")
def run(record: FounderRecord) -> FounderRecord:
    """Read the deck before anything is scored, so no score rests on a disputed figure."""
    has_deck = (record.raw_inputs.get("deck_text") or "").strip()
    record.deck_reading = read_deck(record) if has_deck else {}
    return record


def _names(value: str) -> set[str]:
    """The words that say what a figure is about, with "ARR" for "Annual recurring revenue"."""
    words = re.findall(r"[a-z]+", value.casefold())
    initials = {"".join(word[0] for word in words[start:start + 3]) for start in range(len(words) - 2)}
    return {word for word in words if len(word) > 2 and word not in _FILLER} | initials


def disputing_passage(record: FounderRecord, statement: str) -> dict | None:
    """The passage that contradicts a statement taken from the deck, or None.

    The statement may be reworded, so it has to share both a figure and a word with one side
    of a conflict. A shared figure alone could be about something else.
    """
    numbers, names = _numbers(statement), _names(statement)
    for conflict in record.deck_reading.get("conflicts", []):
        for side, other in (("first", "second"), ("second", "first")):
            if numbers & _numbers(conflict[side]["text"]) and names & _names(f"{conflict['topic']} {conflict[side]['text']}"):
                return conflict[other]
    return None


def conflicts_for_prompt(record: FounderRecord) -> str:
    """The deck's contradictions as lines for a scoring prompt. The quotes are founder text."""
    lines = [
        f'- {conflict["topic"]}: '
        + " versus ".join(
            f'"{passage["text"]}"' + (f' (page {passage["page"]})' if passage["page"] else "")
            for passage in (conflict["first"], conflict["second"])
        )
        for conflict in record.deck_reading.get("conflicts", [])
    ]
    return sanitize_untrusted_text("\n".join(lines), 4000) if lines else "(none found)"
