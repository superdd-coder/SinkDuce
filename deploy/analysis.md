# Python analysis runner

SinkDuce supports built-in Office generation and Python-based document creation. The analysis image includes python-docx, python-pptx, openpyxl, XlsxWriter, pdfplumber and PDFium. During review, LibreOffice Writer and Impress render Python-generated documents and slides inside the worker. Calc recalculates a temporary copy of generated workbooks and converts it to PDF for inspection. The original XLSX remains the download. A missing or busy broker falls back to workbook readback and reports that calculation and print layout were unverified. Rebuild the worker image and restart the broker after upgrading. The application image does not need Calc. Python analysis uses a dedicated, network-disabled container for each active analysis turn. Users continue using the normal chat interface.

## Start on Linux

The host broker requires rootless Docker with cgroup v2 and delegated resource limits, or a Docker daemon with the gVisor runtime configured. Start the broker as a dedicated account with access only to that runtime. The application connects to the broker's local Unix socket. The application and analysis containers have no access to the Docker control socket.

From the source checkout:

```sh
docker build -f docker/Dockerfile.analysis -t sinkduce-analysis:local .
install -d -m 0700 /run/user/"$(id -u)"/sinkduce-analysis
python3 -m src.analysis_workspace.runner \
  --image sinkduce-analysis:local \
  --socket /run/user/"$(id -u)"/sinkduce-analysis/runner.sock
```

For a configured gVisor daemon, add `--runtime runsc`. The broker resolves the locally installed image to an immutable ID at startup. Reload the broker after updating that image. The runner requires only Python on the host. See the [rootless Docker configuration](https://docs.docker.com/engine/security/rootless/) and [gVisor runtime documentation](https://gvisor.dev/docs/) for host prerequisites. The Python data-analysis packages are installed in the dedicated image.

In a separate shell, attach the broker to the source-based Docker deployment:

```sh
export SINKDUCE_ANALYSIS_SOCKET_DIR=/run/user/"$(id -u)"/sinkduce-analysis
docker compose -f docker-compose.build.yml -f docker-compose.analysis.yml up -d --build
```

Use `docker-compose.yml` in place of `docker-compose.build.yml` for an application image that contains this implementation. The application process must be able to connect to the socket. Use a dedicated shared group and `--group-access` if the broker and application run under different user IDs. Keep the directory and socket inaccessible to unrelated users.

## Local macOS testing and desktop use

The host broker can use the Linux VM in a local Docker Desktop installation. Start the broker with a short private socket path, such as `/tmp/sinkduce-analysis-$(id -u)/runner.sock`. For a host-based SinkDuce backend, set `SINKDUCE_ANALYSIS_SOCKET` to that path before starting the app. The desktop app can also connect to a SinkDuce instance with analysis enabled. Bundling a separate Linux VM inside the desktop installer requires a separate packaging and signing validation.

Without a configured broker, the analysis tools are unavailable. Word, PowerPoint, Excel and the existing Web Search remain available according to their normal settings and permissions.

## Validate

```sh
SINKDUCE_TEST_ANALYSIS_IMAGE=sinkduce-analysis:local python -m pytest tests/test_analysis_workspace.py
```

The integration test starts real containers, transfers a read-only input, exercises multiple Python calls, checks outbound network isolation, and verifies that a fresh job does not see the previous job's files. Each account can run one job at a time. At startup, the broker defaults to one slot per two Docker CPUs or 2 GiB of Docker memory, whichever gives fewer slots, bounded to 1–16. A bounded queue waits up to 20 seconds when busy. Use --concurrent to set an explicit limit. Each worker has one CPU and 1 GiB of memory.

The first analysis call starts a worker. The turn closes it on completion. Activity renews the ten-minute idle timeout up to a one-hour lifetime. Individual Python steps have a 60-second timeout. The Docker Desktop override accepts SINKDUCE_ANALYSIS_CONCURRENT (0 for automatic sizing), SINKDUCE_ANALYSIS_IDLE and SINKDUCE_ANALYSIS_LIFETIME (seconds).

Successful steps can save a JSON dictionary named `state` up to 1 MiB. A new worker restores it for the same conversation, account and agent revision after checking source and skill access. The session database keeps at most 64 snapshots, one per scope, for up to 24 hours from the last change. Clearing the dictionary removes the snapshot. Interpreter memory and unpublished working files disappear when the container closes. Published files remain in the chat under normal attachment quotas.

## Docker Desktop app stack

When the SinkDuce app itself runs in Docker Desktop, the host Unix socket cannot always be shared across the VM boundary. The Docker Desktop override runs the trusted broker in the same Linux VM and uses a named volume for its private socket.

```sh
docker build -f docker/Dockerfile.analysis -t sinkduce-analysis:local .
docker compose -f docker-compose.build.yml -f docker-compose.analysis-desktop.yml up -d --build
```

Only the trusted broker receives the Docker control socket. The app shares the broker's socket volume with read-only access, and analysis jobs receive neither socket. Grant access to the broker container and the volume only to deployment operators and the trusted SinkDuce app.
