"""Search in the app's own documentation. Nothing outside the listed files can be read."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from app.domain.errors import not_found

APP_ROOT = Path(__file__).resolve().parents[3]
_PAGE_CHARS = 6000
_EXCERPT_CHARS = 900
_HEADING = re.compile(r"^#{1,4} ", re.MULTILINE)
_WORD = re.compile(r"\w{2,}")


class DocSearch:
    def __init__(self, root: Path = APP_ROOT) -> None:
        self._root = root

    def files(self) -> dict[str, Path]:
        """The only readable files, by name. Links are left out, so they cannot lead elsewhere."""
        candidates = [
            self._root / "AGENTS.md",
            self._root / "design.md",
            *sorted((self._root / "docs").glob("*.md")),
        ]
        return {
            path.relative_to(self._root).as_posix(): path
            for path in candidates
            if path.is_file() and not path.is_symlink()
        }

    def read(self, name: str, offset: int = 0) -> dict[str, object]:
        path = self.files().get(name.strip())
        if path is None:
            raise not_found("Document not found. Call this tool with a query to see names.")
        text = path.read_text(encoding="utf-8", errors="replace")
        start = max(0, offset)
        end = start + _PAGE_CHARS
        return {
            "file": name.strip(),
            "content": text[start:end],
            "next_offset": end if end < len(text) else None,
        }

    def search(self, query: str, limit: int = 5) -> dict[str, object]:
        """The sections that contain the most of the searched words."""
        words = set(_WORD.findall(query.lower()))
        files = self.files()
        found: list[tuple[int, int, dict[str, str]]] = []
        for name, path in files.items():
            text = path.read_text(encoding="utf-8", errors="replace")
            starts = [m.start() for m in _HEADING.finditer(text)]
            for start, end in zip([0, *starts], [*starts, len(text)], strict=True):
                section = text[start:end].strip()
                counts = Counter(_WORD.findall(section.lower()))
                hits = [counts[word] for word in words if counts[word]]
                if hits:
                    entry = {
                        "file": name,
                        "heading": section.splitlines()[0][:120],
                        "excerpt": section[:_EXCERPT_CHARS],
                    }
                    found.append((len(hits), sum(min(n, 5) for n in hits), entry))
        found.sort(key=lambda item: item[:2], reverse=True)
        return {"results": [entry for *_, entry in found[:limit]], "files": list(files)}
