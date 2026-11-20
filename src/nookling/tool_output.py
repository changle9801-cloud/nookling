"""Tool text and pictures, kept separate until the model adapter encodes them."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ToolOutput:
    text: str
    images: list[dict] = field(default_factory=list)  # {data: base64, mime_type: image/...}


def output(value: str | ToolOutput) -> ToolOutput:
    return value if isinstance(value, ToolOutput) else ToolOutput(value)
