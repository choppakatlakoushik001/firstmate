"""Data models for codemap AST blocks, index records, and Archify page plans."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Block:
    """Represents a single code container or control-flow block in the project."""

    id: str
    kind: str  # package, module, class, function, for, while, if, elif, else, try, except, finally, with, match, case
    name: str
    qualname: str
    label: str
    file: str  # POSIX relative path from source_dir (directory path for packages)
    start_line: int
    end_line: int
    parent_id: str | None
    children_ids: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    callers: list[str] = field(default_factory=list)
    external_calls: list[str] = field(default_factory=list)
    page_file: str = ""
    raw_calls: list[tuple[str, str | None]] = field(default_factory=list, repr=False)
    enclosing_class_id: str | None = field(default=None, repr=False)

    def to_index_record(self) -> dict[str, Any]:
        """Serialize block into a compact JSON-lines index record."""
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "qualname": self.qualname,
            "label": self.label,
            "file": self.file,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "parent_id": self.parent_id,
            "calls": self.calls,
            "callers": self.callers,
            "external_calls": self.external_calls,
            "page_file": self.page_file,
        }

    @classmethod
    def from_index_record(cls, data: dict[str, Any]) -> "Block":
        """Deserialize a block from an index.jsonl dictionary."""
        return cls(
            id=data["id"],
            kind=data["kind"],
            name=data.get("name", ""),
            qualname=data.get("qualname", ""),
            label=data["label"],
            file=data["file"],
            start_line=int(data["start_line"]),
            end_line=int(data["end_line"]),
            parent_id=data.get("parent_id"),
            calls=list(data.get("calls", [])),
            callers=list(data.get("callers", [])),
            external_calls=list(data.get("external_calls", [])),
            page_file=data.get("page_file", ""),
        )


@dataclass
class PageSpec:
    """Represents a single rendered Archify architecture HTML page."""

    filename: str
    container_id: str
    parent_href: str | None
    spec: dict[str, Any]
    spec_hash: str
    files: list[str] = field(default_factory=list)
