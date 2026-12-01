"""Settings: config.json (personal, not in git) on top of config.example.json (neutral defaults, in git).

config.json is written by `./jh setup` on the first run. Keys missing from it are taken from the example,
so new settings added to the project reach existing users without editing their file.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .db import ROOT

CONFIG = ROOT / "config.json"
EXAMPLE = ROOT / "config.example.json"


class NotConfigured(RuntimeError):
    pass


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and not k.startswith("_"):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load() -> dict:
    if not CONFIG.exists():
        raise NotConfigured("Job Hunter ещё не настроен: запусти  ./jh setup")
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    if EXAMPLE.exists():
        base = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        # lists in the user's config replace the example ones entirely; only missing keys are filled in
        cfg = _merge(base, cfg)
    return cfg


def save(cfg: dict) -> None:
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def claude_bin(cfg: dict = None) -> str:
    """Path to the Claude Code CLI: config "claude_bin", else PATH, else the default installer location."""
    p = (cfg or {}).get("claude_bin")
    if p and Path(p).expanduser().exists():
        return str(Path(p).expanduser())
    found = shutil.which("claude")
    if found:
        return found
    return str(Path("~/.local/bin/claude").expanduser())


def candidate(cfg: dict) -> dict:
    """The job seeker's profile. Falls back to the original single-user keys for configs made before setup existed."""
    c = dict(cfg.get("candidate") or {})
    p = dict(cfg.get("preferences") or {})
    legacy = cfg.get("application_defaults") or {}
    c.setdefault("name", legacy.get("name", ""))
    c.setdefault("country", "Poland" if not cfg.get("candidate") else "")
    c.setdefault("ui_language", "ru")
    p.setdefault("work_mode", "remote" if cfg.get("remote_only") else "any")
    p.setdefault("contract", legacy.get("contract", ""))
    p.setdefault("expected_rate", legacy.get("expected_rate", ""))
    p.setdefault("availability", legacy.get("availability", ""))
    return {**c, "preferences": p}
