"""Private, expiring preview conversations separated from production chat."""

from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import re
import shutil
import time

from src.config import get_data_dir

TTL_SECONDS = 1800
_ID = re.compile(r"[a-f0-9]{32}\Z")


class PreviewStore:
    def __init__(self, root: Path):
        self.root = root

    @contextmanager
    def _guard(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.root / ".lock").open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    @staticmethod
    def _actor(directory):
        try:
            return json.loads((directory / "owner.json").read_text())["actor"]
        except (OSError, ValueError, KeyError):
            return None

    def _reap_locked(self):
        now = time.time()
        for directory in self.root.iterdir():
            if not _ID.fullmatch(directory.name) or not directory.is_dir():
                continue
            owner = directory / "owner.json"
            timestamp = owner.stat().st_mtime if owner.exists() else directory.stat().st_mtime
            if (directory / ".discard").exists() or now - timestamp > TTL_SECONDS:
                with (directory / ".lease").open("ab") as lease:
                    try:
                        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    shutil.rmtree(directory)

    def reap(self):
        if self.root.exists():
            with self._guard():
                self._reap_locked()

    @contextmanager
    def open(self, preview_id, actor, *, create=False, mutate=False):
        if not _ID.fullmatch(preview_id):
            raise FileNotFoundError("Preview is unavailable")
        directory = self.root / preview_id
        with self._guard():
            self._reap_locked()
            if not directory.exists() and create:
                slots = [path for path in self.root.iterdir() if _ID.fullmatch(path.name) and path.is_dir()]
                if len(slots) >= 40 or sum(self._actor(path) == actor for path in slots) >= 3:
                    raise ValueError("Preview limit reached. Reset an existing preview and try again.")
                directory.mkdir(mode=0o700)
                (directory / "owner.json").write_text(json.dumps({"actor": actor}), encoding="utf-8")
            if self._actor(directory) != actor or (directory / ".discard").exists():
                raise FileNotFoundError("Preview is unavailable")
            lease = (directory / ".lease").open("ab")
            fcntl.flock(lease, fcntl.LOCK_SH)
            (directory / "owner.json").touch()
        try:
            if mutate:
                with (directory / ".run").open("ab") as operation:
                    try:
                        fcntl.flock(operation, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError as exc:
                        raise ValueError("This preview is already running") from exc
                    yield directory
            else:
                yield directory
        finally:
            lease.close()

    def discard(self, preview_id, actor):
        if not _ID.fullmatch(preview_id):
            return
        with self._guard():
            directory = self.root / preview_id
            if self._actor(directory) != actor:
                return
            (directory / ".discard").touch()
            self._reap_locked()


def preview_store():
    return PreviewStore(get_data_dir() / "agent_previews")
