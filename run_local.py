"""Run the standalone application with local PostgreSQL and four worker processes."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
ROLES = ("plot", "character", "dialogue", "critic")


def free_port():
    with socket.socket() as connection:
        connection.bind(("127.0.0.1", 0))
        return connection.getsockname()[1]


def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def ready(url, children):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if any(child.poll() is not None for child in children):
            raise RuntimeError("A service exited. Read the logs in .local/logs.")
        try:
            with urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.2)
    raise TimeoutError(f"Service did not become ready at {url}")


def run(args):
    binary = Path(args.pg_bin) if args.pg_bin else None
    if binary is None and not shutil.which("pg_ctl"):
        mac_binary = Path("/Library/PostgreSQL/18/bin")
        if mac_binary.is_dir():
            binary = mac_binary

    def pg_command(name):
        executable = str(binary / name) if binary else shutil.which(name)
        if not executable or not Path(executable).is_file():
            raise RuntimeError("Install PostgreSQL tools or pass --pg-bin /path/to/bin.")
        return executable

    pg_ctl, initdb = pg_command("pg_ctl"), pg_command("initdb")
    try:
        import psycopg
        import fastapi
        import langgraph
        import google.auth
    except ImportError as error:
        raise RuntimeError("Install app/requirements-lock.txt using this Python environment.") from error
    if args.mode == "live" and (not args.project or not args.model):
        raise ValueError("Live mode requires --project and --model.")
    with socket.socket() as check:
        check.bind(("127.0.0.1", args.port))

    local = ROOT / ".local"
    logs = local / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        socket_dir = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="story-p1-")))
        data = local / "pgdata"
        if data.exists():
            status = subprocess.run([pg_ctl, "-D", str(data), "status"], capture_output=True)
            if status.returncode == 0:
                raise RuntimeError("This folder's database is already running. Stop its launcher first.")
        else:
            subprocess.run([initdb, "-D", str(data), "-A", "trust", "-U", "storylocal",
                            "--no-locale", "-E", "UTF8"], check=True, stdout=subprocess.DEVNULL)
        # Only a private Unix socket accepts database connections on this local path.
        subprocess.run([pg_ctl, "-D", str(data), "-l", str(logs / "postgres.log"),
                        "-o", f"-k {socket_dir} -c listen_addresses='' -p 55432", "-w", "start"],
                       check=True, stdout=subprocess.DEVNULL)
        stack.callback(subprocess.run, [pg_ctl, "-D", str(data), "-m", "fast", "-w", "stop"],
                       check=True, stdout=subprocess.DEVNULL)
        env = dict(os.environ, DATABASE_URL=f"host={socket_dir} port=55432 user=storylocal dbname=postgres",
                   MODEL_MODE=args.mode, SIMULATED_DELAY="0.04", PROJECT=args.project or "",
                   MODEL=args.model or "", METRICS_HOST="127.0.0.1")
        subprocess.run([sys.executable, "-c", "import story; story.initialize()"], cwd=ROOT / "app",
                       env=env, check=True)
        children = []

        def start(name, command, environment):
            log = stack.enter_context((logs / f"{name}.log").open("w"))
            child = subprocess.Popen(command, cwd=ROOT / "app", env=environment, stdout=log, stderr=log)
            stack.callback(stop, child)
            children.append(child)
            return child

        start("web", [sys.executable, "-m", "uvicorn", "web:api", "--host", "127.0.0.1",
                      "--port", str(args.port)], env)
        base = f"http://127.0.0.1:{args.port}"
        ready(base + "/ready", children)
        for role in ROLES:
            port = free_port()
            start(role, [sys.executable, "agent.py"], dict(env, ROLE=role, METRICS_PORT=str(port)))
            ready(f"http://127.0.0.1:{port}/metrics", children)
        print(f"Story application ready at {base}", flush=True)
        print(f"Model mode is {args.mode}. Four worker roles are running.", flush=True)
        print("Press Ctrl-C to stop the app and database. Saved rooms persist in .local/pgdata.", flush=True)
        while True:
            if any(child.poll() is not None for child in children):
                raise RuntimeError("A service exited. Inspect .local/logs and restart the launcher.")
            time.sleep(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--pg-bin", help="Directory containing initdb and pg_ctl")
    parser.add_argument("--mode", choices=("simulated", "live"), default="simulated")
    parser.add_argument("--project", default=os.getenv("PROJECT"))
    parser.add_argument("--model", default=os.getenv("MODEL"))
    try:
        run(parser.parse_args())
    except KeyboardInterrupt:
        print("Local services stopped.")
    except Exception as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(1)
