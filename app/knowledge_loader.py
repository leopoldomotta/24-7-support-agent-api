from pathlib import Path


class KnowledgeLoadError(RuntimeError):
    """Raised when local knowledge cannot be loaded."""


def load_knowledge(directory: Path, max_chars: int = 20_000) -> str:
    if not directory.exists() or not directory.is_dir():
        raise KnowledgeLoadError(f"Knowledge directory not found: {directory}")
    files = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in {".md", ".txt"})
    if not files:
        raise KnowledgeLoadError(f"No .md or .txt files found in {directory}")
    sections: list[str] = []
    total = 0
    for path in files:
        try:
            content = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError) as exc:
            raise KnowledgeLoadError(f"Could not read {path.name}: {exc}") from exc
        if not content:
            continue
        section = f"## {path.stem}\n{content}"
        remaining = max_chars - total
        if remaining <= 0:
            break
        sections.append(section[:remaining])
        total += min(len(section), remaining)
    if not sections:
        raise KnowledgeLoadError("Knowledge files are empty")
    return "\n\n".join(sections)
