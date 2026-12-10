"""Source adapters: the only code that knows where records come from.

The pipeline depends on the small ``SourceAdapter`` protocol, so swapping the bundled JSON files for a real CRM or
Calendar API means writing one new adapter and nothing else.

Adapters are deliberately strict about *file structure* (a missing file or a non-list document is an operational
error, so it raises ``AdapterError``) and deliberately lenient about *record content* (every element is passed on,
because judging content is the normalizer's job and no record may be silently dropped). The one guarantee they add
is a unique ``source_id`` per record, since everything downstream uses it as a key.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

from app.config import Settings
from app.models import RawRecord, Source


class AdapterError(Exception):
    """The source could not be read as a list of records.

    ``str(error)`` names the full path (for server logs); ``public_message`` names only the file, for API clients.
    """

    def __init__(self, path: Path, problem: str) -> None:
        super().__init__(f"{path}: {problem}")
        self.path = path
        self.problem = problem

    @property
    def public_message(self) -> str:
        return f"{self.path.name}: {self.problem}"


class SourceAdapter(Protocol):
    source: Source

    def fetch(self) -> list[RawRecord]: ...


class JsonFileAdapter:
    """Reads a JSON file whose top level is a list of record objects."""

    def __init__(self, path: Path, source: Source, id_field: str) -> None:
        self.path = Path(path)
        self.source: Source = source
        self.id_field = id_field

    def fetch(self) -> list[RawRecord]:
        documents = self._load()
        seen: set[str] = set()
        records: list[RawRecord] = []
        for index, data in enumerate(documents):
            if not isinstance(data, dict):
                raise AdapterError(self.path, f"element {index} is {type(data).__name__}, expected an object")
            source_id, problem = self._assign_id(data.get(self.id_field), index, seen)
            seen.add(source_id)
            records.append(
                RawRecord(source=self.source, source_id=source_id, index=index, data=data, id_problem=problem)
            )
        return records

    def _load(self) -> list[Any]:
        try:
            with self.path.open(encoding="utf-8-sig") as fh:  # tolerate a byte-order mark
                documents = json.load(fh)
        except FileNotFoundError as exc:
            raise AdapterError(self.path, "file not found") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise AdapterError(self.path, f"not valid UTF-8 JSON ({exc})") from exc
        if not isinstance(documents, list):
            raise AdapterError(self.path, f"top level is {type(documents).__name__}, expected a list")
        return documents

    def _assign_id(self, value: Any, index: int, seen: set[str]) -> tuple[str, str | None]:
        """Return a unique id for the record and, if one had to be made up, why.

        A missing or blank id becomes ``<SOURCE>-ROW-<index>``; a repeated id keeps its value for the first record
        and gets a ``~<index>`` suffix on later ones, so the original id stays recognisable.
        """
        if isinstance(value, str):
            given = value.strip()
        elif isinstance(value, int) and not isinstance(value, bool):
            given = str(value)
        else:
            given = ""

        if not given:
            candidate, problem = f"{self.source.upper()}-ROW-{index}", "missing"
        elif given in seen:
            candidate, problem = f"{given}~{index}", "duplicate"
        else:
            return given, None

        # A synthetic id could, in theory, collide with a real one; keep suffixing until it is unique.
        while candidate in seen:
            candidate = f"{candidate}~{index}"
        return candidate, problem


def crm_adapter(settings: Settings) -> JsonFileAdapter:
    return JsonFileAdapter(settings.crm_data_path, "crm", id_field="crm_id")


def calendar_adapter(settings: Settings) -> JsonFileAdapter:
    return JsonFileAdapter(settings.calendar_data_path, "calendar", id_field="event_id")
