"""Check the repository: sources, pack manifests and content, and that the catalog is up to date.

    python tools/check_repo.py

Offline and standard library only. The catalog check rebuilds plugins.json and the packages in a
temporary folder with the pinned build_catalog.py and compares the result with the committed files.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402
import build_catalog  # noqa: E402

REPOSITORY_URL = "https://github.com/dm17ryk/CiloggPlugins"
BRANCH = "main"
# Top-level keys a configuration pack must not have (docs/plugin-repositories.md 4.1).
PROCESS_KEYS = ("capabilities", "executable", "arguments", "actions", "views", "configuration",
                "enabled_by_default")
CONTENT_KEYS = ("previews", "actions", "highlights", "filters", "lua", "decoder_routes",
                "python_decoders")
FILE_CONTENT = ("previews", "actions", "highlights", "filters")
# Files a pack may carry besides its content.
EXTRA_FILES = ("plugin.json", "README.md", "LICENSE")
LUA_MAX_FILES = 8
LUA_MAX_BYTES = 1024 * 1024
# CILogg's JSON preview service gives up above these (docs/plugin-repositories.md 4.2).
MAX_PREVIEWS = 128
MAX_BLOCKS = 4096
ZIP_NAME = re.compile(r"(?P<id>[a-z0-9][a-z0-9._-]*)-(?P<version>\d+\.\d+\.\d+[0-9A-Za-z.+-]*)\.zip")


class Checker:
    def __init__(self, root: Path):
        self.root = root
        self.errors = []
        self.preview_owner = {}

    def error(self, message: str) -> None:
        self.errors.append(message)

    def check_sources(self) -> list:
        try:
            sources = build_catalog.read_sources(self.root / "sources.json", None)
        except build_catalog.CatalogError as error:
            self.error(str(error))
            return []
        listed = {source.folder.resolve() for source in sources}
        for kind in ("packs", "plugins"):
            base = self.root / kind
            folders = sorted(p.parent for p in base.glob("*/plugin.json")) if base.is_dir() else []
            for folder in folders:
                if folder.resolve() not in listed:
                    self.error(f"{folder.relative_to(self.root).as_posix()} is not in sources.json")
        raw = json.loads((self.root / "sources.json").read_text(encoding="utf-8"))
        for item, source in zip(raw["packages"], sources):
            relative = source.folder.relative_to(self.root.resolve()).as_posix()
            if item.get("repository", "self") != "self":
                self.error(f"sources.json {relative}: packages come from this repository only")
            if relative.split("/")[0] not in ("packs", "plugins") or relative.count("/") != 1:
                self.error(f"sources.json {relative}: use packs/<pack> or plugins/<plugin>")
            if relative.startswith("packs/"):
                expected = {"url": REPOSITORY_URL, "path": relative, "branch": BRANCH}
                if source.source_repository != expected:
                    self.error(f"sources.json {relative}: source_repository must be {expected}")
        return sources

    def check_pack(self, folder: Path) -> None:
        where = folder.relative_to(self.root).as_posix()
        try:
            manifest = build_catalog.read_manifest(folder)
        except build_catalog.CatalogError as error:
            self.error(str(error))
            return
        if manifest.get("kind") != "config-pack":
            self.error(f"{where}: a pack under packs/ needs kind config-pack")
            return
        if manifest.get("pack_format") != 1:
            self.error(f"{where}: pack_format must be 1")
        for key in PROCESS_KEYS:
            if key in manifest:
                self.error(f"{where}: a configuration pack cannot have {key}")
        content = manifest["content"]
        unknown = sorted(set(content) - set(CONTENT_KEYS))
        if unknown:
            self.error(f"{where}: unknown content {unknown}")
        used = set(EXTRA_FILES)
        for key in FILE_CONTENT:
            if key in content:
                name = content[key]
                if not isinstance(name, str) or not self.inside(folder, name):
                    self.error(f"{where}: content {key} must name a file in the pack")
                    continue
                used.add(Path(name).as_posix())
        if "previews" in content and Path(content["previews"]).as_posix() in used:
            self.check_previews(folder / content["previews"], where)
        if "actions" in content and (folder / content["actions"]).is_file():
            self.check_json(folder / content["actions"], where)
        if "lua" in content:
            used.update(self.check_lua(folder, content["lua"], where))
        if "python_decoders" in content:
            for decoder in content["python_decoders"] or []:
                module = decoder.get("module") if isinstance(decoder, dict) else None
                if not isinstance(module, str) or not self.inside(folder, module):
                    self.error(f"{where}: python_decoders module must name a file in the pack")
                else:
                    used.add(Path(module).as_posix())
        for path in sorted(folder.rglob("*")):
            relative = path.relative_to(folder).as_posix()
            if path.is_file() and relative not in used:
                self.error(f"{where}: {relative} is not part of the pack content")

    def inside(self, folder: Path, name: str) -> bool:
        path = (folder / name).resolve()
        return folder.resolve() in path.parents and path.is_file()

    def check_json(self, path: Path, where: str):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            self.error(f"{where}: {path.name}: {error}")
            return None

    def check_previews(self, path: Path, where: str) -> None:
        document = self.check_json(path, where)
        if document is None:
            return
        if not isinstance(document, dict) or document.get("version") != 1:
            self.error(f"{where}: {path.name} must be a previews document with version 1")
            return
        previews = document.get("previews") or []
        blocks = document.get("blocks") or []
        if not isinstance(previews, list) or not isinstance(blocks, list):
            self.error(f"{where}: {path.name}: previews and blocks must be lists")
            return
        if len(previews) > MAX_PREVIEWS or len(blocks) > MAX_BLOCKS:
            self.error(f"{where}: {path.name}: more than {MAX_PREVIEWS} previews or "
                       f"{MAX_BLOCKS} blocks")
        names = [p.get("name") for p in previews if isinstance(p, dict)]
        block_names = [b.get("name") for b in blocks if isinstance(b, dict)]
        for kind, items in (("preview", names), ("block", block_names)):
            if len(items) != len(set(items)) or not all(isinstance(n, str) and n for n in items):
                self.error(f"{where}: {path.name}: {kind} names must be unique and not empty")
        for name in names:
            owner = self.preview_owner.setdefault(name, where)
            if owner != where:
                # CILogg refuses to enable a pack whose preview name another enabled pack uses.
                self.error(f"{where}: preview {name!r} is also in {owner}")
        missing = set()
        unresolved = set()

        def references(node):
            if isinstance(node, dict):
                fields = node.get("fields")
                if isinstance(fields, list):
                    # CILogg fills {name} in a block reference from a field of that name in the
                    # same fields list; without one the reference never resolves.
                    named = {f.get("name") for f in fields if isinstance(f, dict)}
                    for field in fields:
                        block = field.get("block") if isinstance(field, dict) else None
                        if isinstance(block, str):
                            for name in re.findall(r"\{([^{}]+)\}", block):
                                if name not in named:
                                    unresolved.add(f"{block} needs a field named {name}")
                block = node.get("block")
                # A name with {placeholders} is resolved at decode time, with fallbacks.
                if isinstance(block, str) and "{" not in block and block not in block_names:
                    missing.add(block)
                for value in node.values():
                    references(value)
            elif isinstance(node, list):
                for value in node:
                    references(value)
        references(document)
        if missing:
            self.error(f"{where}: {path.name} references missing blocks {sorted(missing)}")
        for message in sorted(unresolved):
            self.error(f"{where}: {path.name}: {message}")

    def check_lua(self, folder: Path, lua, where: str) -> set:
        if not isinstance(lua, dict) or not isinstance(lua.get("folder"), str) \
                or not isinstance(lua.get("load"), list):
            self.error(f"{where}: content lua needs folder and load")
            return set()
        base = folder / lua["folder"]
        listed = [f"{Path(lua['folder']).as_posix()}/{name}" for name in lua["load"]]
        present = sorted(p.relative_to(folder).as_posix() for p in base.rglob("*") if p.is_file()) \
            if base.is_dir() else []
        if sorted(listed) != present:
            self.error(f"{where}: lua.load {listed} must list exactly the files of {lua['folder']}")
        if len(listed) > LUA_MAX_FILES:
            self.error(f"{where}: at most {LUA_MAX_FILES} Lua files")
        for name in present:
            if (folder / name).stat().st_size > LUA_MAX_BYTES:
                self.error(f"{where}: {name} is larger than 1 MiB")
        return set(present)

    def check_catalog(self, sources: list) -> None:
        """The committed plugins.json and packages are what the build makes from the sources."""
        with tempfile.TemporaryDirectory(prefix="cilogg-catalog-") as temporary:
            catalog = Path(temporary)
            if (self.root / "packages").is_dir():
                shutil.copytree(self.root / "packages", catalog / "packages")
            result = subprocess.run(build.build_command(catalog, self.root), capture_output=True,
                                    encoding="utf-8", cwd=str(self.root))
            if result.returncode != 0:
                self.error("the catalog does not build: " + result.stderr.strip())
                return
            committed = self.root / "plugins.json"
            fresh = (catalog / "plugins.json").read_text(encoding="utf-8")
            if not committed.is_file() or committed.read_text(encoding="utf-8") != fresh:
                self.error("plugins.json is out of date: run python tools/build.py and commit it")
            new = sorted(p.name for p in (catalog / "packages").iterdir()
                         if not (self.root / "packages" / p.name).exists())
            if new:
                self.error(f"packages/ is missing {new}: run python tools/build.py and commit them")
        ids = {build_catalog.read_manifest(s.folder)["id"] for s in sources
               if (s.folder / "plugin.json").is_file()}
        for path in sorted((self.root / "packages").glob("*")) \
                if (self.root / "packages").is_dir() else []:
            match = ZIP_NAME.fullmatch(path.name)
            if not match or match.group("id") not in ids:
                self.error(f"packages/{path.name} is not a package of a listed source")

    def run(self) -> int:
        sources = self.check_sources()
        for source in sources:
            relative = source.folder.relative_to(self.root.resolve()).as_posix()
            if relative.startswith("packs/"):
                self.check_pack(source.folder)
            else:
                try:
                    build_catalog.read_manifest(source.folder)
                except build_catalog.CatalogError as error:
                    self.error(str(error))
        if sources and not self.errors:
            self.check_catalog(sources)
        for message in self.errors:
            print("ERROR: " + message)
        print("repository checks: " + ("FAILED" if self.errors else f"passed ({len(sources)} packages)"))
        return 1 if self.errors else 0


if __name__ == "__main__":
    sys.exit(Checker(ROOT).run())
