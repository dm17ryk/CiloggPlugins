"""Fail on confidential content in this public repository.

    python tools/scan_confidential.py                  # scan the tracked files and package ZIPs
    python tools/scan_confidential.py FILE...          # scan these files
    python tools/scan_confidential.py --hash TERM...   # print the lines to add to the term list

It looks for:
- terms of private protocols, products, companies and hosts. tools/confidential_terms.txt keeps
  them as "<length> <sha256 of the lowercase term>", so this public repository does not publish
  the names it protects. A term is found inside any run of letters and digits (case ignored);
- phone numbers in international form, IMEI (15 digits, Luhn), ICCID (89 + 16 to 20 digits) and
  MAC addresses;
- IPv4 addresses other than documentation, loopback, any and broadcast addresses;
- e-mail addresses other than example domains;
- credentials: private keys, well-known token formats and assignments such as password = "...".

A finding that is not confidential can be allowed in tools/confidential_allow.txt: one exact text
per line, as the finding prints it, with a comment line above it saying why.
"""

import argparse
import hashlib
import ipaddress
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERMS = ROOT / "tools" / "confidential_terms.txt"
ALLOW = ROOT / "tools" / "confidential_allow.txt"

PATTERNS = (
    ("phone number", re.compile(r"(?<![\w+])\+\d{1,3}[ -]?\(?\d{1,4}\)?(?:[ -]?\d{2,4}){2,4}(?!\w)")),
    ("ICCID", re.compile(r"(?<![0-9A-Za-z])89\d{16,20}F?(?![0-9A-Za-z])")),
    ("MAC address", re.compile(r"(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}([:-]))(?:[0-9A-Fa-f]{2}\1){4}"
                               r"[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])")),
    ("e-mail address", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")),
    ("private key", re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")),
    ("access token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}"
                                r"|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,}"
                                r"|AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9]{32,})")),
    ("credential", re.compile(r"(?i)\b(?:password|passwd|pwd|secret|(?:auth|access|api|bearer|refresh)"
                              r"[_-]?token|api[_-]?key|access[_-]?key"
                              r"|client[_-]?secret)[\"']?\s*[:=]\s*[\"']"
                              r"(?![$<{*]|\s*[\"'])[^\"'\s]{4,}[\"']")),
)
IMEI = re.compile(r"(?<!\d)\d{15}(?!\d)")
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
ALLOWED_NETWORKS = [ipaddress.ip_network(n) for n in (
    "0.0.0.0/32", "127.0.0.0/8", "255.255.255.255/32",
    "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]  # RFC 5737 documentation ranges
EXAMPLE_MAIL = re.compile(r"(?i)@(?:[a-z0-9-]+\.)*example\.(?:com|org|net)$|@users\.noreply\.github\.com$")


def luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char) * (2 if index % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def read_terms(path: Path = TERMS) -> dict:
    """{length: {sha256}} from the term list; # starts a comment."""
    terms = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                length, digest = line.split()
                terms.setdefault(int(length), set()).add(digest.lower())
    return terms


def read_allowed(path: Path = ALLOW) -> set:
    if not path.is_file():
        return set()
    return {line.strip() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")}


def term_hash(term: str) -> str:
    return hashlib.sha256(term.lower().encode("utf-8")).hexdigest()


def find_terms(text: str, terms: dict):
    for match in re.finditer(r"[a-z0-9]+", text.lower()):
        word = match.group(0)
        for length, digests in terms.items():
            for start in range(len(word) - length + 1):
                if term_hash(word[start:start + length]) in digests:
                    yield match.start() + start, text[match.start() + start:
                                                      match.start() + start + length]


def scan_text(text: str, terms: dict, allowed: set):
    """(line, kind, found text) of every finding."""
    findings = []

    def add(position, kind, found):
        if found not in allowed:
            findings.append((text.count("\n", 0, position) + 1, kind, found))
    for position, found in find_terms(text, terms):
        add(position, "confidential term", found)
    for kind, pattern in PATTERNS:
        for match in pattern.finditer(text):
            if kind == "e-mail address" and EXAMPLE_MAIL.search(match.group(0)):
                continue
            add(match.start(), kind, match.group(0))
    for match in IMEI.finditer(text):
        if luhn(match.group(0)):
            add(match.start(), "IMEI", match.group(0))
    for match in IPV4.finditer(text):
        try:
            address = ipaddress.ip_address(match.group(0))
        except ValueError:
            continue
        if not any(address in network for network in ALLOWED_NETWORKS):
            add(match.start(), "IPv4 address", match.group(0))
    return findings


def tracked_files(root: Path) -> list:
    result = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            cwd=str(root), capture_output=True, check=True)
    return [root / name for name in result.stdout.decode("utf-8").split("\0") if name]


def documents(paths):
    """(name, text) of every file, and of every file in a ZIP; binary files are skipped."""
    for path in paths:
        if not path.is_file():
            continue
        yield str(path), path.name  # the file name itself
        data = path.read_bytes()
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as archive:
                for info in archive.infolist():
                    name = f"{path}!{info.filename}"
                    yield name, info.filename
                    text = decode(archive.read(info))
                    if text is not None:
                        yield name, text
            continue
        text = decode(data)
        if text is not None:
            yield str(path), text


def decode(data: bytes):
    if b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hash", action="store_true", help="print term list lines for the terms")
    parser.add_argument("files", nargs="*", type=Path)
    options = parser.parse_args(argv)
    if options.hash:
        for term in options.files:
            print(f"{len(str(term))} {term_hash(str(term))}")
        return 0
    terms, allowed = read_terms(), read_allowed()
    paths = options.files or tracked_files(ROOT)
    count = 0
    for name, text in documents(paths):
        for line, kind, found in scan_text(text, terms, allowed):
            print(f"{name}:{line}: {kind}: {found}")
            count += 1
    print("confidential scan: " + (f"FAILED ({count} findings)" if count else
                                   f"passed ({len(paths)} files)"))
    return 1 if count else 0


if __name__ == "__main__":
    sys.exit(main())
