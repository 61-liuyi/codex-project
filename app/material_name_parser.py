from __future__ import annotations

import re
from pathlib import Path

from .config_store import read_json


class MaterialNameParser:
    def get_config(self) -> dict:
        return read_json("material_config.json", {})

    def parse(self, file_name_or_path: str, config: dict | None = None) -> dict:
        config = config or self.get_config()
        raw_name = Path(file_name_or_path).stem
        regex = config.get("name_parse_regex") or ""
        result = {
            "raw_name": raw_name,
            "material_type": "",
            "editor": "",
            "operator": "",
            "mix_id": "",
            "r_index": "",
            "date_code": "",
            "tags": [],
            "matched": False,
        }
        if regex:
            try:
                match = re.search(regex, raw_name)
                if match:
                    result.update({k: v or "" for k, v in match.groupdict().items()})
                    result["matched"] = True
            except re.error as exc:
                result["parse_error"] = str(exc)
        tags = []
        for rule in config.get("tag_rules") or []:
            text = rule.get("name_contains") or ""
            tag = rule.get("tag") or ""
            if text and tag and text in raw_name:
                tags.append(tag)
        result["tags"] = sorted(set(tags))
        return result

