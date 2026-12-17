"""Host-side broker for single-turn, network-isolated Python containers."""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import logging
import re
import shutil
import signal
import stat
import time
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from src.analysis_workspace.protocol import MAX_CODE, MAX_FILE, receive, safe_name, safe_output_path, send

logger = logging.getLogger(__name__)
_MAX_LOG = 10 * 1024
_LABEL = "org.sinkduce.analysis.namespace"
_PYTHON = "/usr/local/bin/python"
_RUN = """
import json, os, sys, tempfile
sys.path.append('/work')
state = json.loads(sys.stdin.buffer.read(int(sys.argv.pop(1))) or b'{}')
try:
    os.unlink('/work/.analysis-state')
except FileNotFoundError:
    pass
scope = {'__name__': '__main__', 'state': state}
exec(compile(sys.stdin.buffer.read(), '<analysis>', 'exec'), scope)
if isinstance(scope.get('state'), dict):
    try:
        data = json.dumps(scope['state'], allow_nan=False, ensure_ascii=False).encode()
        if len(data) > 1048576:
            raise ValueError()
        with tempfile.NamedTemporaryFile(dir='/work', delete=False) as stream:
            stream.write(data)
        os.replace(stream.name, '/work/.analysis-state')
    except (TypeError, ValueError, RecursionError, OSError):
        print('Analysis state was not saved. Use a JSON dictionary up to 1 MiB.', file=sys.stderr)
"""
_RENDER = """
import pathlib, subprocess, sys, tempfile
with tempfile.TemporaryDirectory(dir='/work') as directory:
    root = pathlib.Path(directory)
    source = root / ('document' + sys.argv[1])
    source.write_bytes(sys.stdin.buffer.read())
    if source.suffix == '.xlsx':
        user = root / 'profile' / 'user'
        user.mkdir(parents=True)
        (user / 'registrymodifications.xcu').write_text(
            '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
            '<item oor:path="/org.openoffice.Office.Calc/Formula/Load">'
            '<prop oor:name="OOXMLRecalcMode" oor:op="fuse"><value>0</value></prop>'
            '</item></oor:items>')
    subprocess.run(['soffice', '-env:UserInstallation=' + (root / 'profile').as_uri(),
                    '--headless', '--convert-to', 'pdf', '--outdir', directory, str(source)],
                   check=True, stdout=subprocess.DEVNULL)
    sys.stdout.buffer.write(source.with_suffix('.pdf').read_bytes())
"""
_INPUT = """
import os, sys, shutil
path = '/inputs/' + sys.argv[1]
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o444)
with os.fdopen(fd, 'wb') as output:
    shutil.copyfileobj(sys.stdin.buffer, output)
"""
_SKILL = """
import io, pathlib, sys, zipfile
root = pathlib.Path('/inputs/skills') / sys.argv[1]
root.mkdir(parents=True, exist_ok=False)
with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as archive:
    for item in archive.infolist():
        path = pathlib.PurePosixPath(item.filename)
        if (item.compress_type != zipfile.ZIP_STORED or path.is_absolute() or '..' in path.parts
                or not path.parts or path.parts[0] not in ('scripts', 'references', 'assets', 'SKILL.md')):
            raise ValueError('Invalid package file')
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as output:
            output.write(archive.read(item))
        target.chmod(0o444)
"""
_OUTPUT = """
import os, sys, shutil, stat
parts = sys.argv[1].split('/')
flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
directory = os.open('/work', flags)
try:
    for part in parts[:-1]:
        child = os.open(part, flags, dir_fd=directory)
        os.close(directory)
        directory = child
    fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
finally:
    os.close(directory)
with os.fdopen(fd, 'rb') as source:
    metadata = os.fstat(source.fileno())
    if not stat.S_ISREG(metadata.st_mode) or not 0 < metadata.st_size <= 50 * 1024**2:
        raise ValueError('Not a publishable file')
    shutil.copyfileobj(source, sys.stdout.buffer, length=131072)
"""
_LIST = r"""
import json, os
names = []
remaining = 4096
flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
def scan(directory, prefix='', depth=1):
    global remaining
    with os.scandir(directory) as entries:
        for entry in entries:
            if len(names) >= 60 or remaining <= 0:
                break
            remaining -= 1
            name = entry.name
            path = prefix + name
            if (not name.strip() or name.startswith('.') or name == '__pycache__'
                    or any(c in '\\:' or ord(c) < 32 for c in name)):
                continue
            try:
                if len(path.encode()) > 220:
                    continue
                if entry.is_file(follow_symlinks=False):
                    names.append(path)
                elif depth < 12 and entry.is_dir(follow_symlinks=False):
                    child = os.open(name, flags, dir_fd=directory)
                    try:
                        scan(child, path + '/', depth + 1)
                    finally:
                        os.close(child)
            except (OSError, UnicodeError):
                continue
scan(os.open('/work', flags))
print(json.dumps({'files': sorted(names), 'truncated': len(names) >= 60 or remaining <= 0}, ensure_ascii=False))
"""


@dataclass(frozen=True)
class Limits:
    concurrent: int = 2
    ttl: int = 3600
    step_timeout: int = 60
    idle: int = 600


def automatic_capacity(cpus, memory):
    # Leave half of Docker's CPU and memory for the app and other services.
    return max(1, min(16, cpus // 2, memory // (2 * 1024**3)))


@dataclass
class Job:
    owner: str
    name: str
    deadline: float
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    input_bytes: int = 0
    hard_deadline: float = float("inf")

    def renew(self, now, idle):
        if self.deadline:
            self.deadline = min(self.hard_deadline, now + idle)


async def _command(args, data=b"", *, timeout=20, limit=_MAX_LOG, truncate=False, merge=False):
    proc = await asyncio.create_subprocess_exec(
        *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT if merge else asyncio.subprocess.DEVNULL,
    )

    async def write_input():
        try:
            for offset in range(0, len(data), 128 * 1024):
                proc.stdin.write(data[offset:offset + 128 * 1024])
                await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

    async def read_output():
        output = bytearray()
        while block := await proc.stdout.read(128 * 1024):
            remaining = limit - len(output)
            if not truncate and len(block) > remaining:
                raise ValueError("Analysis output exceeds the response limit")
            if truncate and merge and len(block) > remaining:
                # Python writes its exception and traceback after any verbose output.
                marker = b"\n... output truncated ...\n"
                head = limit // 2
                data = output + block
                output = data[:head] + marker + data[-(limit - head - len(marker)):]
            else:
                output.extend(block[:remaining])
        return bytes(output)

    writer = asyncio.create_task(write_input())
    try:
        async with asyncio.timeout(timeout):
            output = await read_output()
            await writer
            return await proc.wait(), output
    finally:
        if not writer.done():
            writer.cancel()
            with suppress(asyncio.CancelledError):
                await writer
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            with suppress(Exception):
                await proc.communicate()


class Runner:
    def __init__(self, docker, image, namespace, limits, runtime=""):
        self.docker = docker
        self.image = image
        self.namespace = namespace
        self.limits = limits
        self.runtime = runtime
        self.jobs: dict[str, Job] = {}
        self.released = asyncio.Event()
        self.waiting = 0

    @classmethod
    async def create(cls, image, socket, limits=Limits(), *, runtime=""):
        docker = shutil.which("docker")
        if not docker or not image or image.startswith("-"):
            raise ValueError("A local Docker runtime and an analysis image are required")
        status, raw = await _command([docker, "info", "--format",
                                      "{{json .SecurityOptions}}|{{.OperatingSystem}}"])
        capabilities, _, operating_system = raw.decode().partition("|")
        desktop_vm = operating_system.strip() == "Docker Desktop"
        if status or ("rootless" not in capabilities and not desktop_vm and runtime != "runsc"):
            raise ValueError("Use rootless Docker, an isolated runsc runtime, or a local Docker Desktop VM")
        status, raw = await _command([docker, "info", "--format",
                                      "{{.CgroupVersion}}|{{.MemoryLimit}}|{{.CPUCfsQuota}}|{{.PidsLimit}}"])
        if status or raw.decode().strip() != "2|true|true|true":
            raise ValueError("The analysis runtime must enforce cgroup v2 memory, CPU and process limits")
        status, raw = await _command(
            [docker, "image", "inspect", "--format", "{{.Id}}|{{json .Config}}", image], limit=32 * 1024,
        )
        image_id, _, raw_config = raw.decode().strip().partition("|")
        config = json.loads(raw_config) if raw_config and status == 0 else {}
        if status or not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id) or config.get("Volumes"):
            raise ValueError("Load a dedicated analysis image with no declared volumes")
        if limits.concurrent == 0:
            status, raw = await _command([docker, "info", "--format", "{{.NCPU}} {{.MemTotal}}"])
            if status:
                raise ValueError("Cannot size analysis capacity")
            from dataclasses import replace
            limits = replace(limits, concurrent=automatic_capacity(*map(int, raw.split())))
        namespace = sha256(str(socket.resolve()).encode()).hexdigest()[:16]
        return cls(docker, image_id, namespace, limits, runtime)

    def command(self, *args, **kwargs):
        return _command([self.docker, *args], **kwargs)

    async def start(self, actor, key=None, *, wait=False):
        if not isinstance(actor, str) or not 1 <= len(actor) <= 240:
            raise ValueError("Analysis owner is invalid")
        until = time.monotonic() + (20 if wait else 0)
        while len(self.jobs) >= self.limits.concurrent or any(job.owner == actor for job in self.jobs.values()):
            # Leave broker connections available for active jobs and cleanup.
            if not wait or self.waiting >= self.limits.concurrent:
                raise ValueError("Analysis is busy. Retry when the running task is finished.")
            self.waiting += 1
            self.released.clear()
            try:
                await asyncio.wait_for(self.released.wait(), until - time.monotonic())
            except TimeoutError:
                raise ValueError("Analysis is busy. Retry when the running task is finished.") from None
            finally:
                self.waiting -= 1
        key = uuid4().hex if key is None else key
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key) or key in self.jobs:
            raise ValueError("Analysis job identifier is invalid")
        start_time = time.monotonic()
        job = Job(actor, f"sinkduce-analysis-{self.namespace}-{key}",
                  start_time + min(self.limits.idle, self.limits.ttl), hard_deadline=start_time + self.limits.ttl)
        self.jobs[key] = job
        args = [
            "run", "--detach", "--rm", "--pull=never", "--name", job.name,
            "--label", f"{_LABEL}={self.namespace}", "--network=none", "--ipc=none",
            "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges:true", "--log-driver=none",
            "--user=10001:10001", "--pids-limit=48", "--cpus=1", "--memory=1g", "--memory-swap=1g",
            "--tmpfs=/inputs:rw,nosuid,nodev,noexec,size=104857600,mode=0755",
            "--tmpfs=/work:rw,nosuid,nodev,noexec,size=503316480,uid=10001,gid=10001,mode=0700",
            "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=33554432,mode=1777",
            "--env=HOME=/tmp", "--env=MPLBACKEND=Agg", "--env=MPLCONFIGDIR=/tmp/matplotlib",
            # The numeric worker UID has no passwd home for LibreOffice to discover.
            "--env=UserInstallation=file:///work/.office-profile",
            "--env=OPENBLAS_NUM_THREADS=1", "--env=OMP_NUM_THREADS=1", "--entrypoint", _PYTHON,
        ]
        if self.runtime:
            args += ["--runtime", self.runtime]
        try:
            status, _ = await self.command(*args, self.image, "-I", "-c",
                                           f"import time;time.sleep({self.limits.ttl})")
            if status or self.jobs.get(key) is not job:
                await self.command("rm", "--force", "--volumes", job.name)
                raise ValueError("Could not create the analysis container")
            logger.info("Analysis job started in %.2fs", time.monotonic() - start_time)
            return {"id": key, "image": self.image}
        except BaseException:
            await self.close(key)
            raise

    async def close(self, key):
        job = self.jobs.get(key)
        if job is None:
            return
        # A failed removal must remain visible to the sweeper. The independent
        # container lifetime may already have removed a job before this call.
        job.deadline = 0
        try:
            status, _ = await self.command("rm", "--force", "--volumes", job.name)
            if status:
                status, remaining = await self.command("ps", "-aq", "--filter", f"name=^/{job.name}$")
                if status or remaining.strip():
                    logger.warning("Analysis cleanup pending, will retry")
                    return
        except (OSError, TimeoutError, ValueError):
            logger.warning("Analysis cleanup unavailable, will retry")
            return
        self.jobs.pop(key, None)
        self.released.set()
        logger.info("Analysis job released")

    async def reap(self, *, startup=False):
        if startup:
            status, raw = await self.command("ps", "-aq", "--filter", f"label={_LABEL}={self.namespace}")
            if status:
                raise ValueError("Cannot inspect existing analysis containers")
            for container in raw.decode().split():
                if re.fullmatch(r"[a-f0-9]{12,64}", container):
                    await self.command("rm", "--force", "--volumes", container)
        for key, job in list(self.jobs.items()):
            if job.hard_deadline <= time.monotonic() or (not job.lock.locked() and job.deadline <= time.monotonic()):
                await self.close(key)

    async def operate(self, header, payload):
        operation = header.get("operation")
        if operation == "health":
            return {"available": True, "capacity": self.limits.concurrent, "active": len(self.jobs), "waiting": self.waiting,
                    "idle": self.limits.idle, "ttl": self.limits.ttl}, b""
        if operation == "start":
            return await self.start(header.get("actor"), header.get("job"), wait=header.get("wait") is True), b""
        key = header.get("job")
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key):
            raise ValueError("Analysis workspace is unavailable")
        if operation == "close":
            await self.close(key)
            return {}, b""
        job = self.jobs.get(key)
        if job is None:
            raise ValueError("Analysis workspace expired")
        async with job.lock:
            if job.deadline <= time.monotonic():
                if job.deadline:
                    await self.close(key)
                raise ValueError("Analysis workspace expired")
            try:
                start_time = time.monotonic()
                job.renew(start_time, self.limits.idle)
                result = await self._execute(job, operation, header, payload)
                job.renew(time.monotonic(), self.limits.idle)
                logger.info("Analysis operation %s completed in %.2fs", operation, time.monotonic() - start_time)
                return result
            except TimeoutError:
                await self.close(key)
                raise ValueError("Analysis timed out. Files already published to the chat are retained.") from None

    async def _execute(self, job, operation, header, payload):
        command = ["exec", "-i", "--workdir", "/work"]
        if operation == "input":
            filename = safe_name(header.get("filename"))
        elif operation == "output":
            filename = safe_output_path(header.get("filename"))
        options = dict(timeout=min(self.limits.step_timeout, max(1, job.hard_deadline - time.monotonic())))
        if operation in {"input", "skill"}:
            transfer = _INPUT
            if operation == "skill":
                filename = header.get("skill_id")
                if not isinstance(filename, str) or not re.fullmatch(r"[a-z0-9-]{1,96}", filename):
                    raise ValueError("Invalid Skill identifier")
                transfer = _SKILL
            if not payload or job.input_bytes + len(payload) > 100 * 1024**2:
                raise ValueError("Analysis inputs exceed the workspace limit")
            status, _ = await self.command(*command, "--user", "0:0", job.name, _PYTHON,
                                           "-I", "-c", transfer, filename, data=payload, **options)
            if status:
                raise ValueError("Cannot stage the selected input")
            job.input_bytes += len(payload)
            return {}, b""
        if operation == "render":
            suffix = header.get("suffix")
            if suffix not in (".docx", ".pptx", ".xlsx"):
                raise ValueError("Unsupported preview format")
            status, data = await self.command(*command, job.name, _PYTHON, "-I", "-c", _RENDER,
                                              suffix, data=payload, limit=10 * 1024**2, **options)
            if status or not data.startswith(b"%PDF-"):
                raise ValueError("Office rendering failed. Check the file before publishing.")
            return {}, data
        if operation == "run":
            size = header.get("state_size", 0)
            if type(size) is not int or not 0 <= size <= 1048576 or not 0 < len(payload) - size <= MAX_CODE:
                raise ValueError("Python source exceeds the step limit")
            status, output = await self.command(*command, job.name, _PYTHON, "-I", "-u", "-c", _RUN, str(size),
                                                data=payload, truncate=True, merge=True, **options)
            list_status, response = await self.command(*command, job.name, _PYTHON, "-I", "-c", _LIST,
                                                       limit=32 * 1024, **options)
            listing = {"files": [], "truncated": True}
            if list_status == 0:
                with suppress(ValueError):
                    listing = json.loads(response)
            state = b""
            if status == 0 and "state_size" in header:
                ok, raw = await self.command(*command, job.name, _PYTHON, "-I", "-c", _OUTPUT,
                                             ".analysis-state", limit=1048576, **options)
                if ok == 0:
                    state = raw
            return {"returncode": status, "text": output.decode(errors="replace"), "files": listing["files"],
                    "files_truncated": listing["truncated"]}, state
        if operation == "output":
            status, output = await self.command(*command, job.name, _PYTHON, "-I", "-c", _OUTPUT,
                                                filename, limit=MAX_FILE, **options)
            if status:
                raise ValueError("Output file is missing or cannot be published")
            return {}, output
        raise ValueError("Unknown analysis operation")


@asynccontextmanager
async def serve(socket: Path, runner: Runner, *, group_access=False):
    socket.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with socket.with_suffix(".lock").open("ab") as lease:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if socket.exists():
            if not stat.S_ISSOCK(socket.lstat().st_mode):
                raise ValueError("The analysis socket path is already in use")
            socket.unlink()
        await runner.reap(startup=True)
        capacity = asyncio.Semaphore(max(8, runner.limits.concurrent * 2 + 2))

        async def handle(reader, writer):
            try:
                if capacity.locked():
                    await send(writer, {"error": "Analysis is busy. Retry shortly."})
                    return
                async with asyncio.timeout(84), capacity:
                    try:
                        header, payload = await receive(reader)
                        response, payload = await runner.operate(header, payload)
                        await send(writer, response, payload)
                    except (ValueError, OSError, asyncio.IncompleteReadError) as exc:
                        await send(writer, {"error": str(exc)})
            except (OSError, asyncio.IncompleteReadError, TimeoutError):
                pass
            finally:
                writer.close()

        async def sweep():
            while True:
                await asyncio.sleep(15)
                try:
                    await runner.reap()
                except (OSError, TimeoutError):
                    logger.warning("Analysis workspace cleanup will retry")

        server = await asyncio.start_unix_server(handle, path=socket, backlog=16)
        socket.chmod(0o660 if group_access else 0o600)
        sweeper = asyncio.create_task(sweep())
        try:
            async with server:
                yield
        finally:
            sweeper.cancel()
            with suppress(asyncio.CancelledError):
                await sweeper
            for key in list(runner.jobs):
                with suppress(OSError, TimeoutError):
                    await runner.close(key)
            socket.unlink(missing_ok=True)


async def _main(args):
    socket = Path(args.socket).expanduser().resolve()
    if not 0 <= args.concurrent <= 32 or not 1 <= args.idle <= args.lifetime <= 86400:
        raise ValueError("Choose concurrency 0–32 and a positive idle timeout within a lifetime of up to one day")
    limits = Limits(concurrent=args.concurrent, idle=args.idle, ttl=args.lifetime)
    runner = await Runner.create(args.image, socket, limits, runtime=args.runtime)
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    async with serve(socket, runner, group_access=args.group_access):
        await stop.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the SinkDuce analysis broker")
    parser.add_argument("--socket", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--concurrent", type=int, default=0, help="Concurrent jobs, 0 sizes from Docker resources")
    parser.add_argument("--idle", type=int, default=600)
    parser.add_argument("--lifetime", type=int, default=3600)
    parser.add_argument("--runtime", choices=["runsc"], default="")
    parser.add_argument("--group-access", action="store_true")
    asyncio.run(_main(parser.parse_args()))
