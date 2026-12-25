"""Scan git-tracked files for likely secrets. Standard library only.

    python scripts/scan_secrets.py              scan the tracked files of this repository
    python scripts/scan_secrets.py --self-test  plant fake secrets in a temporary repository and check they are found

Only files that git tracks are read, so an ignored `.env` on a laptop is never opened. Each finding prints the
path, the line and the first six characters of the match, never the whole value.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

# The local database password documented in docker-compose.yml and .env.example. Any other password in a
# database URL is reported.
LOCAL_DB_PASSWORD = "understory"

RULES = [
    ("anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("openai key", re.compile(r"\bsk-(?!ant-)(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}")),
    ("aws access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("google api key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("github token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{60,})\b")),
    ("vercel token", re.compile(r"\bvc[aipkr]_[A-Za-z0-9]{24,}\b")),
    ("slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----")),
]
DB_URL = re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)(?:\+\w+)?://[^:/\s@]+:([^@\s]+)@")
ENV_EXAMPLES = {".env.example", ".env.template", ".env.sample"}


def tracked_files(root):
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True).stdout
    return [p for p in out.decode("utf-8", "replace").split("\0") if p]


def scan(root):
    """Return (findings, files_read). A finding is (path, line_number, kind, first six characters)."""
    findings = []
    files = tracked_files(root)
    for rel in files:
        name = Path(rel).name
        if name == ".env" or (name.startswith(".env.") and name not in ENV_EXAMPLES):
            findings.append((rel, 1, "tracked env file", ""))
        path = Path(root, rel)
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), start=1):
            for kind, pattern in RULES:
                for match in pattern.finditer(line):
                    findings.append((rel, number, kind, match.group(0)[:6]))
            for match in DB_URL.finditer(line):
                if match.group(1) != LOCAL_DB_PASSWORD:
                    findings.append((rel, number, "database password", match.group(1)[:6]))
    return findings, len(files)


def self_test():
    # Each fake is assembled from pieces so this file itself does not contain a literal secret.
    fakes = {
        "anthropic key": "sk-ant-" + "a" * 30,
        "openai key": "sk-" + "b" * 30,
        "aws access key": "AKIA" + "C" * 16,
        "google api key": "AIza" + "d" * 35,
        "github token": "ghp_" + "e" * 36,
        "vercel token": "vcp_" + "f" * 30,
        "slack token": "xoxb-" + "1" * 12,
        "private key": "-----BEGIN " + "RSA PRIVATE KEY-----",
        "database password": "postgresql://app:" + "hunter2hunter2" + "@db.internal/app",
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        (root / "planted.txt").write_text("\n".join(fakes.values()) + "\n")
        (root / "clean.txt").write_text(
            "task-observer config and postgresql://understory:understory@localhost:5432/understory\n"
        )
        (root / ".env").write_text("ANTHROPIC_API_KEY=\n")
        (root / "untracked.txt").write_text(fakes["anthropic key"] + "\n")
        subprocess.run(["git", "add", "planted.txt", "clean.txt", ".env"], cwd=root, check=True)
        findings, _ = scan(root)
    kinds = sorted(kind for _, _, kind, _ in findings)
    expected = sorted(list(fakes) + ["tracked env file"])
    wrong_files = {path for path, *_ in findings} - {"planted.txt", ".env"}
    if kinds != expected or wrong_files:
        print(f"self-test FAILED: found {kinds}, expected {expected}, unexpected files {sorted(wrong_files)}")
        return 1
    print(f"self-test passed: {len(findings)} planted secrets found; clean and untracked files ignored")
    return 0


def main(argv):
    if argv == ["--self-test"]:
        return self_test()
    if argv:
        print(__doc__)
        return 2
    root = Path(__file__).resolve().parent.parent
    findings, count = scan(root)
    for path, number, kind, shown in findings:
        print(f"{path}:{number}: {kind}: {shown}{'...' if shown else ''}")
    if findings:
        print(f"{len(findings)} likely secret(s) in tracked files")
        return 1
    print(f"no likely secrets in {count} tracked files")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
