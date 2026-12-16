"""Finds file/line citations in an answer and checks them against the repo.

A citation is a path-like token containing at least one "/" and a file
extension (bare filenames like "auth.ts" are not counted — conservative).
It resolves when it is an exact repo path, or a unique suffix of one
(e.g. "src/lib/encryption.ts" -> "apps/node-backend/src/lib/encryption.ts").
Chunk paths carry an absolute /tmp/repo-clones/<job>/ prefix, which is
stripped first.

A line reference is "lines 12-30", "line 12", "L12", or ":12[-30]" within 40
characters after the path on the same line. It is:
  - in_range:  1 <= start <= end <= the file's line count
  - grounded:  in_range AND it overlaps a chunk the agent actually retrieved
"""

import re
from pathlib import Path

CLONE_PREFIX = re.compile(r"^/tmp/repo-clones/[^/]+/")
PATH_RE = re.compile(r"(?<![\w/.\-@])((?:/tmp/repo-clones/[^/\s`]+/)?(?:[\w.\-\[\]()]+/)+[\w.\-\[\]()]+\.[A-Za-z]{1,5})(?![\w/])")
LINE_RE = re.compile(r"^[^\n]{0,40}?(?:\blines?\s*|\bL|:)(\d+)(?:\s*(?:-|–|to)\s*L?(\d+))?")


class RepoIndex:
    def __init__(self, clone: Path, tracked_files: list[str]):
        self.clone = clone
        self.files = set(tracked_files)
        self._line_counts: dict[str, int] = {}

    def resolve(self, token: str) -> str | None:
        path = CLONE_PREFIX.sub("", token).lstrip("./")
        if path in self.files:
            return path
        matches = [f for f in self.files if f.endswith("/" + path)]
        return matches[0] if len(matches) == 1 else None

    def line_count(self, path: str) -> int:
        if path not in self._line_counts:
            data = (self.clone / path).read_bytes()
            self._line_counts[path] = data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1)
        return self._line_counts[path]


def check_answer(answer: str, repo: RepoIndex, retrieved_spans: list | None = None) -> dict:
    spans = [(CLONE_PREFIX.sub("", f), s, e) for f, s, e in (retrieved_spans or [])]
    citations = []
    for m in PATH_RE.finditer(answer or ""):
        resolved = repo.resolve(m.group(1))
        entry = {"token": m.group(1), "resolved": resolved, "line": None, "in_range": False, "grounded": False}
        lm = LINE_RE.match(answer[m.end():])
        if lm:
            start = int(lm.group(1))
            end = int(lm.group(2) or start)
            entry["line"] = [start, end]
            if resolved:
                entry["in_range"] = 1 <= start <= end <= repo.line_count(resolved)
                entry["grounded"] = entry["in_range"] and any(
                    f == resolved and start <= e and end >= s for f, s, e in spans
                )
        citations.append(entry)

    return {
        "citations": citations,
        "n_path_tokens": len(citations),
        "n_resolved": sum(c["resolved"] is not None for c in citations),
        "has_valid_file_citation": any(c["resolved"] for c in citations),
        "has_valid_line_citation": any(c["in_range"] for c in citations),
        "has_grounded_line_citation": any(c["grounded"] for c in citations),
    }
