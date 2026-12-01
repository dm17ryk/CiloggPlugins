"""Install, enable and exercise every package of plugins.json in a private CILogg.

    python tests/install_packs.py --cilogg <cilogg.exe> [--tshark <tshark.exe> --text2pcap <text2pcap.exe>]

For each catalog entry it checks the package ZIP against the entry's SHA-256, installs the ZIP the
way Plugins and Packs > Install does, enables it, checks what CILogg reports for it, and decodes
the lines of tests/cases/<id>.json with the installed pack only. Every configuration pack needs a
cases file. The CILogg copy runs offscreen with its own settings; a CILogg you run is not touched.
"""

import argparse
import hashlib
import json
import os
import sys
import tempfile
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cilogg_host import Host  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests" / "cases"


def rows(node):
    """Every field row of a preview_message answer, nested rows included."""
    for row in node or []:
        yield row
        yield from rows(row.get("children"))


def field_values(result: dict) -> dict:
    values = {}
    for row in rows(result.get("fields")):
        columns = row.get("columns") or []
        if len(columns) >= 2:
            values.setdefault(columns[0], []).append(columns[1])
    return values


def check_case(host, case: dict, failures: list) -> None:
    result = host.command("preview_message", {
        "text": case["text"], "reassemble": False, "decoder": case.get("decoder", "json"),
        "timeoutMs": 10000})
    where = f"case {case['text']!r}"
    values = field_values(result)
    if result.get("previewName") != case["preview"]:
        failures.append(f"{where}: preview {result.get('previewName')!r}, expected "
                        f"{case['preview']!r} ({json.dumps(result)[:300]})")
        return
    if "Error" in values:
        failures.append(f"{where}: decode error {values['Error']}")
    for name, expected in case.get("fields", {}).items():
        if expected not in values.get(name, []):
            failures.append(f"{where}: field {name} is {values.get(name)}, expected {expected!r}")


def install(host, entry: dict, failures: list) -> dict:
    """Install and enable one catalog entry from its ZIP; the get_plugins entry, or None."""
    name = urllib.parse.unquote(entry["url"].rsplit("/", 1)[-1])
    archive = ROOT / "packages" / name
    if not archive.is_file():
        failures.append(f"{entry['id']}: packages/{name} is missing")
        return None
    if hashlib.sha256(archive.read_bytes()).hexdigest() != entry["sha256"]:
        failures.append(f"{entry['id']}: packages/{name} does not match its catalog SHA-256")
        return None
    with tempfile.TemporaryDirectory(prefix="cilogg-pack-src-") as source:
        request = Path(source) / "install.json"
        request.write_text(json.dumps({"path": str(archive)}), encoding="utf-8")
        code, started = host.cli("--action", "plugin_manage", "--plugin-operation", "install",
                                 "--json-file", str(request))
    job = started.get("jobId") or started.get("job", {}).get("id")
    if code != 0 or not job:
        failures.append(f"{entry['id']}: install was not accepted: exit {code}, {started}")
        return None
    status = host.wait_job(job)
    if status["state"] not in ("succeeded", "completed") or status.get("error"):
        failures.append(f"{entry['id']}: install failed: {json.dumps(status)[:600]}")
        return None
    # A pack installs disabled; enabling it loads its items.
    code, enabled = host.cli("--action", "plugin_manage", "--plugin-operation", "enable",
                             "--plugin-id", entry["id"])
    if code != 0:
        failures.append(f"{entry['id']}: enable was not accepted: exit {code}, {enabled}")
        return None
    if enabled.get("jobId"):
        status = host.wait_job(enabled["jobId"])
        if status["state"] not in ("succeeded", "completed") or status.get("error"):
            failures.append(f"{entry['id']}: enable failed: {json.dumps(status)[:600]}")
            return None
    _, plugins = host.cli("--action", "get_plugins")
    listed = [p for p in plugins.get("plugins", []) if p.get("id") == entry["id"]]
    if not listed:
        failures.append(f"{entry['id']} is not installed: {json.dumps(plugins)[:400]}")
        return None
    plugin = listed[0]
    print(f"installed {entry['id']}:",
          {k: plugin.get(k) for k in ("version", "enabled", "error", "contents")})
    if plugin.get("version") != entry["version"]:
        failures.append(f"{entry['id']}: installed version {plugin.get('version')}, "
                        f"expected {entry['version']}")
    if not plugin.get("enabled") or plugin.get("error"):
        failures.append(f"{entry['id']}: not enabled cleanly: {plugin.get('error')}")
    if sorted(plugin.get("contents") or []) != sorted(entry.get("contents") or []):
        failures.append(f"{entry['id']}: installed contents {plugin.get('contents')}, catalog "
                        f"{entry.get('contents')}")
    return plugin


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cilogg", type=Path, default=os.environ.get("CILOGG_EXE"),
                        required=not os.environ.get("CILOGG_EXE"))
    parser.add_argument("--tshark", type=Path, default=os.environ.get("TSHARK"))
    parser.add_argument("--text2pcap", type=Path, default=os.environ.get("TEXT2PCAP"))
    options = parser.parse_args()
    catalog = json.loads((ROOT / "plugins.json").read_text(encoding="utf-8"))
    failures = []
    entries = {entry["id"]: entry for entry in catalog["plugins"]}  # one per id for os/arch any
    for entry in entries.values():
        # A fresh host per package: its cases decode with that package alone, so one pack's
        # broad previews cannot take another pack's lines.
        with Host(options.cilogg, options.tshark, options.text2pcap) as host:
            plugin = install(host, entry, failures)
            if plugin is None or entry.get("kind") != "config-pack":
                continue
            cases_path = CASES / f"{entry['id']}.json"
            if not cases_path.is_file():
                failures.append(f"{entry['id']}: tests/cases/{cases_path.name} is missing")
                continue
            cases = json.loads(cases_path.read_text(encoding="utf-8"))["cases"]
            before = len(failures)
            for case in cases:
                check_case(host, case, failures)
            print(f"{entry['id']}: {len(cases)} cases, {len(failures) - before} failed")
    for failure in failures:
        print("FAIL " + failure)
    print("pack install: " + ("FAILED" if failures else f"passed ({len(entries)} packages)"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
