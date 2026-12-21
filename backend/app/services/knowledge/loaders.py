"""Turn uploaded files and fetched HTML into text.

HTML becomes Markdown, so headings, tables and lists keep their layout: an address stays on
its own line and a table keeps its rows, which the chunker and the grounding check rely on.
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import PurePath

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}


class UnsupportedDocument(ValueError):
    """The file type is not allowed or its text cannot be read."""


@dataclass
class LoadedText:
    title: str
    text: str
    published_at: date | None = None
    links: list[str] = field(default_factory=list)  # link targets found in the main text
    link_density: float = 0.0  # share of the main text's characters that are link anchors


_FRONT_TITLE = re.compile(r"^title:\s*[\"']?(.+?)[\"']?\s*$", re.I | re.M)


def _title_from_text(text: str, fallback: str) -> str:
    """First heading-like line, or ``title:`` from YAML front matter."""
    if text.lstrip().startswith("---"):
        front, _, rest = text.lstrip()[3:].partition("\n---")
        match = _FRONT_TITLE.search(front)
        if match:
            return match.group(1).strip()
        text = rest or text
    for line in text.splitlines():
        line = line.strip().lstrip("#").strip()
        if 3 <= len(line) <= 200 and any(ch.isalnum() for ch in line):
            return line
    return fallback


def load_file(data: bytes, filename: str) -> LoadedText:
    """Extract text from a PDF, DOCX, TXT or MD upload."""
    suffix = PurePath(filename).suffix.lower()
    stem = PurePath(filename).stem or "Document"
    if suffix not in ALLOWED_EXTENSIONS:
        raise UnsupportedDocument(
            f"Unsupported file type '{suffix or 'none'}'. Upload PDF, DOCX, TXT or MD."
        )

    try:
        if suffix == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            text = "\n\n".join((page.extract_text() or "") for page in reader.pages)
            meta_title = (reader.metadata.title if reader.metadata else None) or ""
            title = meta_title.strip() or _title_from_text(text, stem)
        elif suffix == ".docx":
            from docx import Document

            doc = Document(io.BytesIO(data))
            parts = []
            for para in doc.paragraphs:
                if not para.text.strip():
                    continue
                style = (para.style.name or "").lower() if para.style is not None else ""
                parts.append(f"# {para.text}" if style.startswith("heading") else para.text)
            text = "\n\n".join(parts)
            title = (doc.core_properties.title or "").strip() or _title_from_text(text, stem)
        else:
            text = data.decode("utf-8", errors="replace")
            title = _title_from_text(text, stem)
            if text.lstrip().startswith("---"):  # drop YAML front matter from the body
                _, sep, body = text.lstrip()[3:].partition("\n---")
                text = body.split("\n", 1)[-1] if sep else text
    except UnsupportedDocument:
        raise
    except Exception as exc:  # noqa: BLE001 - corrupt or encrypted files
        raise UnsupportedDocument(f"Could not read {filename}: {exc}") from exc

    if not text.strip():
        raise UnsupportedDocument(f"{filename} contains no extractable text (scanned PDF?).")
    return LoadedText(title=title[:300], text=text)


_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    match = _DATE.search(value)
    if not match:
        return None
    try:
        return date(int(match[1]), int(match[2]), int(match[3]))
    except ValueError:
        return None


_MD_LINK = re.compile(r"(!?)\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def unlink_markdown(markdown: str) -> tuple[str, list[str], float]:
    """(text with each ``[anchor](url)`` reduced to its anchor, the urls, link density).

    The link targets are kept apart: a URL inside a passage adds noise tokens to the keyword
    index and the embedding, and the citation already carries the page address. Images
    (``![alt](src)``) are dropped from the text.
    """
    links: list[str] = []
    anchor_chars = 0

    def repl(match: re.Match) -> str:
        nonlocal anchor_chars
        if match.group(1):  # image
            return ""
        links.append(match.group(3))
        anchor_chars += len(re.sub(r"\s+", "", match.group(2)))
        return match.group(2)

    text = _MD_LINK.sub(repl, markdown)
    visible = len(re.sub(r"\s+", "", text)) or 1
    return text, links, min(1.0, anchor_chars / visible)


def _fallback_text(html: str) -> str:
    """All visible text of the page when trafilatura finds no main content."""
    try:
        from lxml import html as lxml_html

        tree = lxml_html.fromstring(html)
    except Exception:  # noqa: BLE001 - unparseable markup
        return ""
    for junk in tree.xpath("//script|//style|//noscript|//nav|//header|//footer|//form"):
        junk.drop_tree()
    blocks = []
    for el in tree.xpath("//h1|//h2|//h3|//h4|//p|//li|//td|//th|//pre"):
        flat = " ".join(el.text_content().split())
        if flat:
            level = el.tag[1] if el.tag in ("h1", "h2", "h3", "h4") else ""
            blocks.append(f"{'#' * int(level)} {flat}" if level else flat)
    return "\n\n".join(blocks)


def html_to_markdown(html: str, url: str | None = None) -> str:
    """Main content as Markdown (tables and links kept); plain text, then raw blocks, as fallbacks."""
    import trafilatura

    for options in (
        # include_formatting keeps bold/italic and list markers, so emphasis and lists survive
        dict(output_format="markdown", include_tables=True, include_links=True, include_formatting=True,
             favor_precision=True),
        dict(output_format="markdown", include_tables=True, include_links=True, include_formatting=True,
             favor_recall=True),
        dict(output_format="txt", include_tables=True, favor_recall=True),
    ):
        try:
            out = trafilatura.extract(html, url=url, include_comments=False, **options)
        except Exception as exc:  # noqa: BLE001 - one bad page must not stop the crawl
            logger.info("trafilatura failed for %s: %s", url, exc)
            out = None
        if out and out.strip():
            return out
    return _fallback_text(html)


def html_to_text(html: str, url: str | None = None) -> LoadedText | None:
    """Main-content extraction with trafilatura (drops nav, ads, scripts, banners), as Markdown."""
    import trafilatura

    markdown = html_to_markdown(html, url)
    if not markdown.strip():
        return None
    text, links, density = unlink_markdown(markdown)
    if not text.strip():
        return None
    try:
        meta = trafilatura.extract_metadata(html, default_url=url)
    except Exception:  # noqa: BLE001
        meta = None
    meta_doc = (meta.as_dict() if meta is not None else {}) or {}
    title = (meta_doc.get("title") or "").strip() or _title_from_text(text, url or "Untitled page")
    return LoadedText(
        title=title[:300], text=text, published_at=_parse_date(meta_doc.get("date")),
        links=links, link_density=round(density, 3),
    )
