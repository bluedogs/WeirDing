"""Document parsers for WeirDing.

Supports EPUB (via ebooklib + BS4 with zipfile fallback) and plain text files.
Heavy imports (ebooklib, bs4) are lazy-loaded to keep startup fast.
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from html import unescape
from pathlib import Path


@dataclass
class Chapter:
    """A single chapter extracted from a document."""
    title: str
    text: str

    @property
    def word_count(self) -> int:
        return len(self.text.split())


# ---------------------------------------------------------------------------
# HTML cleaning
# ---------------------------------------------------------------------------


def _clean_html(html_content: str) -> str:
    """Strip HTML tags and normalise whitespace."""
    if not html_content:
        return ""
    try:
        from bs4 import BeautifulSoup  # lazy import

        soup = BeautifulSoup(html_content, "html.parser")
        for tag in soup(["script", "style"]):
            tag.decompose()
        text = soup.get_text()
        lines = (line.strip() for line in text.splitlines())
        chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
        return " ".join(chunk for chunk in chunks if chunk)
    except Exception:
        pass
    # Regex fallback
    html_content = re.sub(
        r"<style[^>]*>.*?</style>", "", html_content,
        flags=re.DOTALL | re.IGNORECASE,
    )
    html_content = re.sub(
        r"<script[^>]*>.*?</script>", "", html_content,
        flags=re.DOTALL | re.IGNORECASE,
    )
    html_content = re.sub(r"<[^>]+>", " ", html_content)
    html_content = unescape(html_content)
    html_content = re.sub(r"\s+", " ", html_content)
    return html_content.strip()


# ---------------------------------------------------------------------------
# EPUB parsing
# ---------------------------------------------------------------------------


def _parse_epub_ebooklib(file_path: Path) -> list[Chapter]:
    """Extract chapters from EPUB using ebooklib (primary method)."""
    import ebooklib  # lazy
    from ebooklib import epub  # lazy
    from bs4 import BeautifulSoup  # lazy

    book = epub.read_epub(str(file_path))
    chapters: list[Chapter] = []
    chapter_num = 0

    for item_id, _linear in book.spine:
        try:
            item = book.get_item_by_id(item_id)
            if item and isinstance(item, ebooklib.ITEM_DOCUMENT):
                content = item.get_body_content()
                if not content:
                    continue
                if isinstance(content, bytes):
                    content = content.decode("utf-8", errors="ignore")

                # Detect title from heading tags
                title: str | None = None
                try:
                    soup = BeautifulSoup(str(content), "html.parser")
                    for tag_name in ("h1", "h2", "h3"):
                        heading = soup.find(tag_name)
                        if heading:
                            title = heading.get_text(strip=True)
                            break
                except Exception:
                    pass

                if not title:
                    chapter_num += 1
                    title = f"Chapter {chapter_num}"

                clean_text = _clean_html(str(content))
                if clean_text.strip():
                    chapters.append(Chapter(title=title, text=clean_text))
        except Exception:
            continue

    return chapters


def _parse_epub_zipfile(file_path: Path) -> list[Chapter]:
    """Fallback: extract chapters by reading HTML files from the EPUB zip."""
    chapters: list[Chapter] = []
    chapter_num = 0
    with zipfile.ZipFile(file_path, "r") as zf:
        for name in zf.namelist():
            if name.lower().endswith((".html", ".xhtml", ".htm")):
                try:
                    raw = zf.read(name).decode("utf-8", errors="ignore")
                    clean = _clean_html(raw)
                    if clean.strip():
                        chapter_num += 1
                        chapters.append(Chapter(
                            title=f"Chapter {chapter_num}",
                            text=clean,
                        ))
                except Exception:
                    continue
    return chapters


def parse_epub(file_path: Path) -> list[Chapter]:
    """Extract chapters from an EPUB file.

    Tries ebooklib first for proper spine-order + title detection,
    then falls back to raw zipfile extraction.

    Args:
        file_path: Path to the EPUB file.

    Returns:
        List of Chapter objects.

    Raises:
        RuntimeError: If no text could be extracted.
    """
    for method in (_parse_epub_ebooklib, _parse_epub_zipfile):
        try:
            chapters = method(file_path)
            if chapters:
                return chapters
        except Exception:
            continue
    raise RuntimeError(f"Failed to extract text from {file_path}")


# ---------------------------------------------------------------------------
# Plain text parsing
# ---------------------------------------------------------------------------


def parse_txt(file_path: Path) -> list[Chapter]:
    """Parse a plain text file into chapters.

    Splits on triple-newline boundaries. If a segment starts with a short
    first line (<=80 chars), that line is used as the chapter title.

    Args:
        file_path: Path to the text file.

    Returns:
        List of Chapter objects.
    """
    raw = file_path.read_text(encoding="utf-8", errors="ignore")
    segments = re.split(r"\n{3,}", raw)
    chapters: list[Chapter] = []
    chapter_num = 0

    for segment in segments:
        segment = segment.strip()
        if not segment:
            continue

        lines = segment.split("\n", 1)
        first_line = lines[0].strip()

        if len(lines) > 1 and len(first_line) <= 80:
            title = first_line
            text = lines[1].strip()
        else:
            chapter_num += 1
            title = f"Section {chapter_num}"
            text = segment

        if text:
            chapters.append(Chapter(title=title, text=text))

    return chapters


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------

_PARSERS = {
    ".epub": parse_epub,
    ".txt": parse_txt,
    ".text": parse_txt,
}


def parse_document(file_path: Path) -> list[Chapter]:
    """Parse a document into chapters based on file extension.

    Supported formats: .epub, .txt, .text

    Args:
        file_path: Path to the document.

    Returns:
        List of Chapter objects.

    Raises:
        ValueError: If the file extension is not supported.
    """
    ext = file_path.suffix.lower()
    parser = _PARSERS.get(ext)
    if parser is None:
        raise ValueError(
            f"Unsupported file format: {ext!r}. "
            f"Supported: {', '.join(sorted(_PARSERS))}"
        )
    return parser(file_path)
