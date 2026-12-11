from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

from .models import ServiceCreateRequest, ServiceRecord, ServiceUpdateRequest


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower()).strip("-")
    return slug or "service"


def normalize_unit(unit: str) -> str:
    u = unit.strip()
    if not u:
        return u
    if "." not in u:
        return f"{u}.service"
    return u


class ServiceRegistry:
    """JSON-backed persistent registry of user-managed dashboard services."""

    def __init__(self, file_path: Path) -> None:
        self.file_path = file_path
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self._records: Dict[str, ServiceRecord] = {}
        self.load()

    def load(self) -> None:
        if not self.file_path.is_file():
            self._records = {}
            return
        try:
            raw = json.loads(self.file_path.read_text(encoding="utf-8"))
            items = raw.get("services", []) if isinstance(raw, dict) else []
            self._records = {}
            for item in items:
                rec = ServiceRecord.model_validate(item)
                self._records[rec.id] = rec
        except Exception:
            self._records = {}

    def save(self) -> None:
        payload = {"services": [rec.model_dump() for rec in self._records.values()]}
        tmp = self.file_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.file_path)

    def list_all(self) -> List[ServiceRecord]:
        return list(self._records.values())

    def get(self, service_id: str) -> Optional[ServiceRecord]:
        return self._records.get(service_id)

    def find_by_unit(self, unit: str) -> Optional[ServiceRecord]:
        norm = normalize_unit(unit)
        for rec in self._records.values():
            if normalize_unit(rec.unit) == norm:
                return rec
        return None

    def seed_if_empty(self, defaults: List[ServiceRecord]) -> None:
        if self._records or self.file_path.is_file():
            return
        for rec in defaults:
            self._records[rec.id] = rec
        self.save()

    def create(self, req: ServiceCreateRequest) -> ServiceRecord:
        unit = normalize_unit(req.unit)
        if not unit:
            raise ValueError("Unit name is required")
        base_id = slugify(req.id or req.name or unit.removesuffix(".service"))
        sid = base_id
        counter = 2
        while sid in self._records:
            sid = f"{base_id}-{counter}"
            counter += 1

        web_url = req.web_url
        if not web_url and req.port:
            web_url = f"http://127.0.0.1:{req.port}"

        rec = ServiceRecord(
            id=sid,
            name=req.name.strip() or sid,
            unit=unit,
            description=req.description.strip(),
            category=req.category.strip() or "service",
            port=req.port,
            web_url=web_url,
            health_url=req.health_url,
            working_dir=req.working_dir.strip() if req.working_dir else None,
            log_file=req.log_file.strip() if req.log_file else None,
            extra_config_files=[p.strip() for p in req.extra_config_files if p.strip()],
            tags=[t.strip() for t in req.tags if t.strip()],
            pinned=req.pinned,
        )
        self._records[sid] = rec
        self.save()
        return rec

    def update(self, service_id: str, req: ServiceUpdateRequest) -> ServiceRecord:
        rec = self._records.get(service_id)
        if not rec:
            raise KeyError(f"Service '{service_id}' not found")
        data = rec.model_dump()
        patch = req.model_dump(exclude_unset=True)
        if "unit" in patch and patch["unit"]:
            patch["unit"] = normalize_unit(patch["unit"])
        data.update(patch)
        updated = ServiceRecord.model_validate(data)
        self._records[service_id] = updated
        self.save()
        return updated

    def delete(self, service_id: str) -> bool:
        if service_id not in self._records:
            return False
        del self._records[service_id]
        self.save()
        return True
