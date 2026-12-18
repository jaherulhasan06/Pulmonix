"""Small JSON settings file kept in the data folder (so backups carry it). The theme stays in QSettings."""
from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULTS = {"institution": "", "unit": "", "prepared_by": "", "report_include_name": True, "phone": "", "email": "",
            "website": "", "address": "", "services": "", "sig_tech": "", "sig_rad": "", "sig_cons": ""}
MAX_TEXT = 120


class AppSettings:
    def __init__(self, path):
        self.path = Path(path)
        self.values = dict(DEFAULTS)
        self.load()

    def load(self):
        self.values = dict(DEFAULTS)
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            try:                                   # unreadable file: keep a copy, start from defaults
                self.path.replace(self.path.with_suffix(".bad"))
            except OSError:
                pass
            return
        if isinstance(raw, dict):
            for k, default in DEFAULTS.items():
                v = raw.get(k, default)
                if isinstance(default, bool):
                    self.values[k] = bool(v) if isinstance(v, bool) else default
                else:
                    self.values[k] = str(v).strip()[:MAX_TEXT] if isinstance(v, str) else default

    def get(self, key):
        return self.values[key]

    def set(self, key, value):
        if key not in DEFAULTS:
            raise KeyError(key)
        self.values[key] = bool(value) if isinstance(DEFAULTS[key], bool) else str(value).strip()[:MAX_TEXT]
        self.save()

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.values, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def report_options(self) -> dict:
        v = self.values
        return {"institution": v["institution"], "unit": v["unit"], "prepared_by": v["prepared_by"],
                "include_name": v["report_include_name"], "phone": v["phone"], "email": v["email"],
                "website": v["website"], "address": v["address"], "services": v["services"],
                "sig_tech": v["sig_tech"], "sig_rad": v["sig_rad"], "sig_cons": v["sig_cons"]}
