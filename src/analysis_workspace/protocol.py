"""Bounded file and control messages over a local Unix socket."""
import asyncio
import json
import struct
from pathlib import Path

MAX_FILE = 50 * 1024**2
MAX_HEADER = 64 * 1024
MAX_CODE = 32 * 1024


class WorkspaceLost(ValueError):
    """The broker removed this job, so its ID can no longer be used."""


def safe_name(value) -> str:
    if (not isinstance(value, str) or not value.strip() or value in {".", ".."} or
            len(value.encode("utf-8")) > 220 or any(char in value for char in "/\\:") or
            any(ord(char) < 32 for char in value)):
        raise ValueError("Use a single workspace filename")
    return value


def safe_output_path(value) -> str:
    """Only output reads may traverse ordinary directories under /work."""
    if not isinstance(value, str):
        raise ValueError("Choose a workspace output path")
    value = value.removeprefix("/work/")
    parts = value.split("/")
    if (len(parts) > 12 or len(value.encode("utf-8")) > 220
            or any(part.startswith(".") or part == "__pycache__" for part in parts)):
        raise ValueError("Choose a relative file path inside /work")
    return "/".join(safe_name(part) for part in parts)


async def receive(reader, *, limit=MAX_FILE):
    size = struct.unpack("!I", await reader.readexactly(4))[0]
    if not 0 < size <= MAX_HEADER:
        raise ValueError("Invalid runner message")
    header = json.loads(await reader.readexactly(size))
    if not isinstance(header, dict):
        raise ValueError("Invalid runner header")
    size = header.get("size")
    if type(size) is not int or not 0 <= size <= limit:
        raise ValueError("Runner message exceeds the file limit")
    return header, await reader.readexactly(size)


async def send(writer, header, payload=b""):
    data = json.dumps({**header, "size": len(payload)}, ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_HEADER or len(payload) > MAX_FILE:
        raise ValueError("Runner response exceeds the message limit")
    writer.write(struct.pack("!I", len(data)) + data)
    for offset in range(0, len(payload), 128 * 1024):
        writer.write(payload[offset:offset + 128 * 1024])
        await writer.drain()
    await writer.drain()


async def request(path: Path, operation: str, *, payload=b"", timeout=85, **fields):
    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_unix_connection(str(path))
            try:
                await send(writer, {"operation": operation, **fields}, payload)
                header, result = await receive(reader)
                if error := header.get("error"):
                    if error.startswith(("Analysis timed out", "Analysis workspace expired")):
                        raise WorkspaceLost(error)
                    raise ValueError(error)
                return header, result
            finally:
                writer.close()
    except (OSError, asyncio.IncompleteReadError, TimeoutError) as exc:
        raise ValueError("The analysis runner is unavailable or did not respond in time") from exc
