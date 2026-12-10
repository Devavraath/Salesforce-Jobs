"""Source registry.

Company career-site sources are configured in collector/companies/*.json:
    {"companies": [{"company": "...", "platform": "...", "key": "...", ...platform cfg...}]}
Each adapter module exports PLATFORMS = {"platform-name": AdapterClass}.
An adapter class may set india_scoped=True when its endpoint only returns India.
"""
from __future__ import annotations

import importlib
import json
import os

from .. import config
from .adzuna import Adzuna
from .base import Source

ADAPTER_MODULES = ["ats", "employers", "html_sites", "partners"]
COMPANIES_DIR = config.ROOT / "collector" / "companies"


def platforms() -> dict[str, type]:
    out: dict[str, type] = {}
    for mod in ADAPTER_MODULES:
        try:
            m = importlib.import_module(f"{__name__}.{mod}")
        except ModuleNotFoundError as e:
            if e.name == f"{__name__}.{mod}":
                continue   # module not written yet
            raise
        for k, v in getattr(m, "PLATFORMS", {}).items():
            if k in out:
                raise ValueError(f"platform {k!r} defined twice")
            out[k] = v
    return out


def company_configs() -> list[dict]:
    cfgs: list[dict] = []
    for f in sorted(COMPANIES_DIR.glob("*.json")):
        cfgs.extend(json.loads(f.read_text())["companies"])
    keys = [f"{c['platform']}:{c['key']}" for c in cfgs]
    dupes = {k for k in keys if keys.count(k) > 1}
    if dupes:
        raise ValueError(f"duplicate source names in companies/*.json: {dupes}")
    return cfgs


def all_sources() -> list[Source]:
    sources: list[Source] = []
    adz = Adzuna()
    adz.india_scoped = True          # the /jobs/in/ endpoint only returns India
    sources.append(adz)

    plats = platforms()
    if "jooble" in plats and os.environ.get("JOOBLE_API_KEY"):
        sources.append(plats["jooble"]())

    for cfg in company_configs():
        if not cfg.get("enabled", True):
            continue
        cls = plats.get(cfg["platform"])
        if cls is None:
            raise ValueError(f"Unknown platform {cfg['platform']!r} for {cfg['company']}")
        src = cls(cfg)
        if not getattr(src, "india_scoped", False):
            # Workday with an India facet / SmartRecruiters country=in only return India
            src.india_scoped = bool(cfg.get("facets")) or cfg["platform"] == "smartrecruiters" \
                or bool(cfg.get("india_scoped"))
        sources.append(src)
    return sources
