"""Conservative, auditable Unicode and whitespace normalization."""

from __future__ import annotations

import unicodedata


def clean_text(text: str) -> str:
    """Normalize Unicode and whitespace without changing punctuation or diacritics."""
    normalized = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\u00a0", " ").replace("\u202f", " ")
    lines: list[str] = []
    for line in normalized.split("\n"):
        line = "".join(
            character
            for character in line
            if character in "\t\n" or unicodedata.category(character) != "Cc"
        )
        lines.append(" ".join(line.split()))

    output: list[str] = []
    for line in lines:
        if not line:
            if output and output[-1] != "":
                output.append("")
            continue
        output.append(line)
    return "\n".join(output).strip()
