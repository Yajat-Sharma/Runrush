"""
Every check to run before merging, in one command:

    python scripts/check.py              tests, lint and security scan
    python scripts/check.py --postgres   the same, plus tests on a throwaway local Postgres

Nothing here can reach the live database: the tests set their own address, and
the Postgres it starts lives in a temporary folder that is removed afterwards.
"""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE = ["app.py", "core.py", "cli.py", "schema_setup.py", "db.py", "config.py", "extensions.py", "ml_predictor.py",
        "routes", "services", "utils", "models"]
# The slow files go first so each part gets a share of them
SLOW = ["test_smoke_guardrail.py", "test_workout_matcher.py", "test_ai_running_plan.py", "test_ml_predictor.py"]


def start(name, command, **env):
    log = tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace")
    process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, **env})
    return name, process, log


def start_tests(parts):
    files = sorted((ROOT / "tests").glob("test_*.py"), key=lambda f: (f.name not in SLOW, -f.stat().st_size))
    return [
        start(f"tests {i + 1}/{parts}",
              [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *map(str, files[i::parts])])
        for i in range(parts)
    ]


def find_postgres():
    for folder in (ROOT / "pgsql" / "bin", *Path("/usr/lib/postgresql").glob("*/bin")):
        if list(folder.glob("initdb*")):
            return folder
    found = shutil.which("initdb")
    return Path(found).parent if found else None


class ThrowawayPostgres:
    """A private server on a free port, with its data in a temporary folder."""

    def __enter__(self):
        tools = find_postgres()
        if not tools:
            sys.exit("Postgres isn't installed here (no initdb). Leave out --postgres, or let CI run those tests.")
        self.pg_ctl = str(tools / "pg_ctl")
        self.folder = tempfile.mkdtemp(prefix="runrush-pg-")
        self.data = str(Path(self.folder) / "data")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        quiet = {"check": True, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        subprocess.run([str(tools / "initdb"), "-D", self.data, "-U", "postgres", "-A", "trust", "-E", "UTF8",
                        "--locale=C"], **quiet)
        subprocess.run([self.pg_ctl, "-D", self.data, "-o", f"-p {port} -c listen_addresses=127.0.0.1",
                        "-l", str(Path(self.folder) / "log"), "-w", "start"], **quiet)
        return f"postgresql://postgres@127.0.0.1:{port}/postgres"

    def __exit__(self, *_):
        subprocess.run([self.pg_ctl, "-D", self.data, "-m", "immediate", "-w", "stop"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(self.folder, ignore_errors=True)


def finish(jobs):
    failed = []
    for name, process, log in jobs:
        code = process.wait()
        log.seek(0)
        output = log.read().strip()
        print(f"{'ok  ' if code == 0 else 'FAIL'} {name}: {output.splitlines()[-1] if output else 'no output'}")
        if code:
            failed.append((name, output))
    for name, output in failed:
        print(f"\n===== {name} =====\n{output[-4000:]}")
    return not failed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--postgres", action="store_true", help="also test on a throwaway local Postgres")
    args = parser.parse_args()
    began = time.time()

    jobs = start_tests(min(8, max(2, (os.cpu_count() or 2) * 2 // 3)))
    jobs.append(start("lint", [sys.executable, "-m", "ruff", "check", "--select", "F,E9", *CODE]))
    jobs.append(start("security scan", [sys.executable, "-m", "bandit", "-q", "-r", *CODE, "-lll"]))
    if args.postgres:
        with ThrowawayPostgres() as url:
            jobs.append(start("postgres", [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                           "tests_postgres"], TEST_POSTGRES_URL=url))
            good = finish(jobs)
    else:
        good = finish(jobs)
    print(f"\n{'All checks passed' if good else 'Some checks failed'} in {time.time() - began:.0f}s")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
