"""Who said what: the user's own words versus what IdeaForm assumed.

An improved prompt (``prompt_improver``) stays one plain, editable text. Every detail the user
did not give ends with ``(assumption)``, and what only the user can answer sits under
"Open questions". Every later stage reads those marks, so an assumption can never turn into
a fact "from your words", whichever way the user edited the text in between.
"""

from __future__ import annotations

import re

ASSUMPTION_MARK = "(assumption)"
OPEN_QUESTIONS = "Open questions"

_MARK = re.compile(r"\(assumption\)", re.IGNORECASE)
_BULLET = re.compile(r"^\s*[-*•]\s+")
_SENTENCE = re.compile(r"(?<=[.!?)])\s+(?=[A-Z0-9\"'])")
_WORD = re.compile(r"[a-z0-9]{4,}")

# added to the extraction prompts only when the text carries marks
MARKED_TEXT_RULES = (
    f'The text was completed by IdeaForm before you read it. Details ending in "{ASSUMPTION_MARK}" '
    "are IdeaForm's suggestions, not the user's words: use them as working details, treat them "
    "as not stated by the user, and never copy the mark into your output. Lines under "
    f'"{OPEN_QUESTIONS}" are unanswered: they are missing information, never requirements or facts.'
)


def is_marked(text: str) -> bool:
    """True for a text that carries assumptions or open questions of an improved prompt."""
    return bool(_MARK.search(text)) or any(_is_questions_heading(line) for line in text.splitlines())


def _is_questions_heading(line: str) -> bool:
    return line.strip().rstrip(":").lower() == OPEN_QUESTIONS.lower()


def without_open_questions(text: str) -> str:
    """Drop the "Open questions" heading and the bullets under it; text after them stays."""
    out: list[str] = []
    skipping = False
    for line in text.splitlines():
        if _is_questions_heading(line):
            skipping = True
            continue
        if skipping and _BULLET.match(line):
            continue
        skipping = False
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def open_questions(text: str) -> list[str]:
    """The questions still listed under "Open questions"."""
    found: list[str] = []
    inside = False
    for line in text.splitlines():
        if _is_questions_heading(line):
            inside = True
        elif inside and _BULLET.match(line):
            found.append(_BULLET.sub("", line).strip())
        else:
            inside = False
    return [q for q in found if q]


def stated_text(text: str) -> str:
    """Only what the user said or confirmed: no assumptions, no open questions.

    A text without marks comes back unchanged. If everything is an assumption there is nothing
    of the user's to keep, so the whole text is returned rather than an empty idea.
    """
    if not is_marked(text):
        return text
    blocks: list[str] = []
    for block in re.split(r"\n\s*\n", without_open_questions(text)):
        lines = block.splitlines()
        has_bullets = any(_BULLET.match(line) for line in lines)
        kept: list[str] = []
        for line in lines:
            if not _MARK.search(line):
                kept.append(line)
            elif not _BULLET.match(line):  # prose: drop the marked sentences only
                rest = " ".join(s for s in _SENTENCE.split(line) if not _MARK.search(s)).strip()
                if rest:
                    kept.append(rest)
        # a heading whose bullets are all gone says nothing
        if kept and (not has_bullets or any(_BULLET.match(line) for line in kept)):
            blocks.append("\n".join(kept))
    return "\n\n".join(blocks).strip() or text


def stated_in(description: str, user_text: str, share: float = 0.5) -> bool:
    """True when at least ``share`` of the row's key words (4+ letters) occur in the user's text."""
    words = set(_WORD.findall(description.lower()))
    if not words:
        return False
    said = set(_WORD.findall(user_text.lower()))
    # crude stemming so "borrow"/"borrowing" and "tool"/"tools" match
    said |= {w.rstrip("s") for w in said} | {w[:-3] for w in said if w.endswith("ing")}
    hits = sum(1 for w in words if w in said or w.rstrip("s") in said)
    return hits / len(words) >= share
