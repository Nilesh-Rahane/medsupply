"""Markdown heading-tree parser preserving section titles and hierarchy paths."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class ParsedSection:
    section_title: str
    section_path: str
    level: int
    body: str


_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")


def parse_markdown_sections(content: str, doc_name: str) -> list[ParsedSection]:
    """Parse Markdown content into ordered sections preserving heading hierarchy."""
    lines = content.splitlines()
    sections: list[ParsedSection] = []
    heading_stack: list[tuple[int, str]] = []
    current_title = doc_name
    current_path = doc_name
    current_level = 0
    buffer: list[str] = []

    def _flush() -> None:
        text = "\n".join(buffer).strip()
        if text:
            sections.append(
                ParsedSection(
                    section_title=current_title,
                    section_path=current_path,
                    level=current_level,
                    body=text,
                )
            )
        buffer.clear()

    for line in lines:
        match = _HEADING_RE.match(line.strip())
        if match:
            _flush()
            level = len(match.group(1))
            title = match.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            current_title = title
            current_path = " > ".join(item[1] for item in heading_stack)
            current_level = level
        else:
            buffer.append(line)

    _flush()
    return sections
