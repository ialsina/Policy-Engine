"""Shared result and issue types used across all validators."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"


@dataclass
class Issue:
    severity: Severity
    message: str
    path: str = ""
    field: str = ""

    def __str__(self) -> str:
        location = self.path
        if self.field:
            location = f"{location}#{self.field}" if location else self.field
        prefix = "ERROR" if self.severity == Severity.ERROR else "WARN "
        if location:
            return f"  {prefix}  {location}: {self.message}"
        return f"  {prefix}  {self.message}"


@dataclass
class ValidationResult:
    label: str = ""
    issues: list[Issue] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not any(i.severity == Severity.ERROR for i in self.issues)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == Severity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == Severity.WARNING)

    def error(self, message: str, path: str = "", field: str = "") -> None:
        self.issues.append(Issue(Severity.ERROR, message, path, field))

    def warning(self, message: str, path: str = "", field: str = "") -> None:
        self.issues.append(Issue(Severity.WARNING, message, path, field))

    def print_report(self) -> None:
        header = f"=== {self.label} ===" if self.label else "=== Validation ==="
        print(header)
        for issue in self.issues:
            print(str(issue))
        if self.passed:
            suffix = f" ({self.warning_count} warning(s))" if self.warning_count else ""
            print(f"  OK    All checks passed{suffix}")
        else:
            print(f"\n  {self.error_count} error(s) found.", flush=True)
