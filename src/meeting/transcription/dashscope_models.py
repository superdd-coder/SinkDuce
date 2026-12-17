"""Meeting ASR protocols. A catalog entry alone does not define a wire format."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

import httpx

Mode = Literal["file", "realtime"]
ADAPTERS = {"dashscope_funasr": "file", "dashscope_funasr_realtime": "realtime"}
FILE = "qwen-audio-3.1-asr-flash-filetrans"
STREAM = "qwen-audio-3.1-asr-flash-streaming"


@dataclass(frozen=True)
class Profile:
    mode: Mode
    hints: int
    instant_words: bool
    legacy: bool = False
    semantic_punctuation: bool = False
    supports_keep_dialect: bool = False


PROFILES = {
    FILE: Profile("file", 4, True, supports_keep_dialect=True),
    STREAM: Profile("realtime", 4, True, supports_keep_dialect=True),
    "fun-asr": Profile("file", 1, False),
    "fun-asr-realtime": Profile("realtime", 1, False, semantic_punctuation=True),
    "qwen-audio-3.0-asr-flash-filetrans": Profile("file", 4, True, legacy=True),
    "qwen-audio-3.0-asr-flash-streaming": Profile("realtime", 4, True, legacy=True, semantic_punctuation=True),
}


def profile(mode: Mode, model: str) -> Profile | None:
    # Only dated snapshots of an explicitly supported family inherit its protocol.
    base = re.sub(r"-[0-9]{4}-[0-9]{2}-[0-9]{2}$", "", model)
    result = PROFILES.get(base)
    return result if result and result.mode == mode else None


def choices(mode: Mode, listed=()) -> list[str]:
    stable = [name for name, p in PROFILES.items() if p.mode == mode and not p.legacy]
    snapshots = {m for m in listed if m not in stable and (p := profile(mode, m)) and not p.legacy}
    return stable + sorted(snapshots, reverse=True)


async def discover(client: httpx.AsyncClient, key: str) -> set[str]:
    names: set[str] = set()
    count = 0
    for page in range(1, 11):
        response = await client.get(
            "https://dashscope.aliyuncs.com/api/v1/models",
            params={"capabilities": "ASR", "page_no": page, "page_size": 50},
            headers={"Authorization": f"Bearer {key}"},
        )
        response.raise_for_status()
        payload = response.json()
        output = payload.get("output") if isinstance(payload, dict) else None
        if not isinstance(output, dict) or not isinstance(output.get("models"), list):
            raise ValueError("Missing DashScope model catalog")
        rows = output["models"]
        names.update(row["model"] for row in rows if isinstance(row, dict) and isinstance(row.get("model"), str))
        count += len(rows)
        if not rows or count >= int(output.get("total", count)):
            return names
    raise ValueError("Incomplete DashScope model catalog")
