#!/usr/bin/env python3
import pathlib
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
FILES = sorted(ROOT.glob(".github/workflows/*.yml")) + sorted(
    ROOT.glob(".github/actions/*/action.yml")
)


def run_steps(document):
    for job in (document.get("jobs") or {}).values():
        if isinstance(job, dict):
            yield from (job.get("steps") or [])
    runs = document.get("runs") or {}
    if isinstance(runs, dict):
        yield from (runs.get("steps") or [])


def main():
    failures = 0
    for path in FILES:
        document = yaml.safe_load(path.read_text())
        if not isinstance(document, dict):
            print(f"{path}: not a YAML mapping", file=sys.stderr)
            failures += 1
            continue
        for step in run_steps(document):
            if not isinstance(step, dict) or "run" not in step:
                continue
            shell = step.get("shell") or "bash"
            if "bash" not in shell and shell != "sh":
                continue
            label = step.get("name") or "unnamed step"
            with tempfile.NamedTemporaryFile("w", suffix=".sh") as handle:
                handle.write(step["run"])
                handle.flush()
                result = subprocess.run(
                    ["bash", "-n", handle.name],
                    capture_output=True,
                    text=True,
                )
            if result.returncode != 0:
                failures += 1
                print(f"{path.relative_to(ROOT)}: {label}", file=sys.stderr)
                print(result.stderr.rstrip(), file=sys.stderr)
    if failures:
        print(f"{failures} invalid run block(s)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
