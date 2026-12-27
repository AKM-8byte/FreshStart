# FreshStart

**Test the package your users install, not just the code you developed.**

A release can pass every test in your checkout and still fail when a user installs
it from a wheel. Missing package data, forgotten dependencies and broken imports
often surface only in a clean consumer environment.

FreshStart inspects a Python wheel without executing it. When you explicitly
opt in, it installs that exact artifact in a new temporary virtual environment
and runs your chosen smoke checks from an empty consumer directory.

## Try it in 30 seconds

Requires Python 3.10+ with the standard-library `venv` and `ensurepip` modules.
The tool itself has no runtime dependencies.

```bash
python demo/make_wheels.py
python -m freshstart demo/dist/freshstart_demo-0.1.0-py3-none-any.whl --run --import freshstart_demo
python -m freshstart demo/dist/freshstart_demo-0.2.0-py3-none-any.whl --run --import freshstart_demo
```

The first wheel installs and imports. The second also installs successfully,
but importing it fails because the wheel references a module it does not ship.
FreshStart returns 1 for the failing consumer check.

## Use on your own project

Build a wheel with your project's normal build tool first (for example,
`python -m build --wheel`; this command is not part of FreshStart).

```bash
# Inspect only; no package code executes.
python -m freshstart dist/my_package-1.0.0-py3-none-any.whl

# Explicitly execute smoke checks on a trusted wheel.
python -m freshstart dist/my_package-1.0.0-py3-none-any.whl \
  --run --import my_package --entrypoint my-tool

# Local wheels for dependencies, JSON for CI.
python -m freshstart dist/my_package-1.0.0-py3-none-any.whl \
  --run --import my_package --wheelhouse ./dependency-wheels --json
```

To install the CLI itself locally:
```bash
python -m pip install .
freshstart --help
```

## Compare a release before publishing (new in v0.2)

```bash
python demo/make_wheels.py
python -m freshstart demo/dist/freshstart_demo-0.2.0-py3-none-any.whl \
  --compare demo/dist/freshstart_demo-0.1.0-py3-none-any.whl \
  --fail-on-removed-entrypoints --json
```

The synthetic old release includes a `freshstart-demo` command; the candidate
removes its module and command. The comparison lists added, removed and changed
payload files using verified content hashes, and flags removed console script
names. By default removals are warnings; the opt-in strict flag fails on removed
commands. An intentional breaking change can still be legitimate: review the
report, rather than treating every file removal as incompatible.
The two wheels must declare the same distribution. No previous-release wheel
code executes. The comparison uses only local files and excludes versioned
`dist-info` metadata from payload counts.

## What it checks

- Static wheel structure, metadata and RECORD path coverage.
- **v0.2:** stream and verify each RECORD content hash and size before installation.
- **v0.2:** validate declared console script syntax and warn about missing target modules; dependencies may provide those modules.
- **v0.2:** optional local previous-release comparison and actionable failed-step hints.
- A fresh virtual environment with a temporary HOME and no user site packages.
- Installation from the exact local wheel, with pip's package index disabled.
- `pip check` for dependency conflicts/missing requirements.
- Explicit module imports and CLI `--help` checks.
- Exit status, bounded failure output, per-step timeout and JSON reporting.

No source checkout is added to the consumer's import path. The inspected wheel
is not modified. The temporary environment is removed after the run.
Exit codes: **0** checks passed; **1** check failed; **2** invalid CLI arguments.

## Trust boundary

**A virtual environment is not a security sandbox.** `--run` executes code from
the target wheel and dependencies under your OS user permissions, including
potential Python startup hooks. Only run trusted artifacts in an environment
where you are comfortable executing them. For untrusted code use a properly
isolated container/VM with filesystem and network restrictions.
FreshStart does not pass your ordinary shell environment into the smoke subprocesses.
It disables package-index lookup, rejects direct-reference wheel dependencies,
and accepts local dependency wheels. It does not enforce network isolation.
Failure output can contain data emitted by package code; review before sharing.
Static inspection checks archive structure and verifies the wheel's own RECORD
digests, not an independent digital signature or cryptographic authenticity.
An attacker can rewrite both a file and its RECORD. It cannot prove a package is
safe. v0.2 bounds compressed and uncompressed archive sizes to 512 MiB,
member count to 100,000, and individual metadata reads to 2 MiB.
It accepts the supported SHA-2/SHA-3/BLAKE2 hash algorithms, rejects missing
digests except RECORD itself and legacy signature sidecars, and is not a full
wheel-specification validator. Larger ML wheels are currently outside scope.
Explicit smoke checks are not inferred; choose representative imports/CLIs.

## CI

Run the command in a job after the trusted project's normal wheel build, e.g.:

```yaml
- name: Build wheel
  run: python -m build --wheel
- name: First-install smoke check
  run: |
    python -m freshstart dist/my_package-1.0.0-py3-none-any.whl \
      --run --import my_package --json
```

This assumes FreshStart is available in the job's working environment; install
it from a trusted local checkout or wheel. It does not require a GitHub token.

## Development

```bash
python -m unittest discover -s tests -v
```

This version targets Python wheels only. Not yet implemented: source-package
building, npm, container builds, Windows integration verification, package
signatures, or automatic GitHub publishing. Linux end-to-end tests are included.

## Version history

- v0.2.0: verified RECORD integrity; local release comparison; removed-command
  guard; static entrypoint diagnostics; actionable runtime failure hints.
- v0.1.0: initial archive inspection and clean consumer smoke tests.

MIT licensed. Contributions welcome.
