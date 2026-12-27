"""Reproduce the successful and intentionally failing wheel checks."""
from pathlib import Path
import subprocess
import sys

from make_wheels import make_wheel

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    good = make_wheel(ROOT / "demo" / "dist")
    broken = make_wheel(ROOT / "demo" / "dist", broken=True)
    contract = ROOT / "demo" / "release-contract.json"
    checks = [
        ("1. Static release contract (no execution)", 0, [good, "--contract", contract]),
        ("2. Good wheel in a clean consumer environment", 0,
         [good, "--run", "--import", "freshstart_demo", "--entrypoint", "freshstart-demo"]),
        ("3. Broken wheel: install succeeds, import fails (expected)", 1,
         [broken, "--run", "--import", "freshstart_demo"]),
        ("4. Release comparison: removed CLI fails strict guard (expected)", 1,
         [broken, "--compare", good, "--fail-on-removed-entrypoints"]),
        ("5. Release contract: missing payload/command blocks execution (expected)", 1,
         [broken, "--contract", contract, "--run", "--import", "freshstart_demo"]),
    ]
    for title, expected, args in checks:
        print(f"\n=== {title} ===", flush=True)
        result = subprocess.run(
            [sys.executable, "-m", "freshstart", *map(str, args)],
            cwd=ROOT, check=False,
        )
        if result.returncode != expected:
            print(f"Unexpected exit code: {result.returncode}, wanted {expected}", file=sys.stderr)
            return 1
    print("\nDemo successful: all five checks returned the expected exit codes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
