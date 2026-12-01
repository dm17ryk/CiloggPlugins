"""Unit tests of tools/scan_confidential.py and tools/check_repo.py.

    python -m unittest discover -s tests -p "test_*.py"
"""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_repo  # noqa: E402
import scan_confidential as scan  # noqa: E402


def kinds(text, terms=None, allowed=()):
    return [kind for _, kind, _ in scan.scan_text(text, terms or {}, set(allowed))]


class ScannerTest(unittest.TestCase):
    def test_terms_are_found_by_hash_inside_words_and_ignore_case(self):
        terms = {6: {scan.term_hash("secret")}}
        self.assertEqual(kinds("a TopSecret_value", terms), ["confidential term"])
        self.assertEqual(kinds("a secre value", terms), [])

    def test_phone_numbers(self):
        self.assertIn("phone number", kinds("call +44 20" + " 7946 0958 now"))
        self.assertIn("phone number", kinds('"+9725' + '01234567"'))
        self.assertEqual(kinds("version 1.2.3, value +5"), [])

    def test_imei_needs_a_valid_luhn_digit(self):
        self.assertEqual(kinds("imei 4901542" + "03237518"), ["IMEI"])
        self.assertEqual(kinds("count 4901542" + "03237519"), [])

    def test_iccid_and_mac(self):
        self.assertIn("ICCID", kinds("iccid 899720" + "2015085019520"))
        self.assertIn("MAC address", kinds("mac 3C:71:BF" + ":12:34:56"))
        self.assertIn("MAC address", kinds("mac 3c-71-bf" + "-12-34-56"))
        self.assertEqual(kinds("time 10:15:02.123"), [])

    def test_ip_addresses_outside_documentation_ranges(self):
        self.assertEqual(kinds("host 10.1" + ".2.3"), ["IPv4 address"])
        for allowed in ("192.0.2.10", "198.51.100.1", "203.0.113.5", "0.0.0.0", "127.0.0.1"):
            self.assertEqual(kinds("host " + allowed), [], allowed)

    def test_mail_addresses_except_examples(self):
        self.assertEqual(kinds("ask someone" + "@company.test.org"), ["e-mail address"])
        self.assertEqual(kinds("ask someone@example.com"), [])

    def test_credentials(self):
        key = "-----BEGIN RSA " + "PRIVATE KEY-----"
        self.assertEqual(kinds(key), ["private key"])
        self.assertEqual(kinds("token " + "ghp_" + "a" * 36), ["access token"])
        self.assertEqual(kinds('{"password": "' + 'hunter22"}'), ["credential"])
        self.assertEqual(kinds("password = '" + "s3cretvalue'"), ["credential"])
        self.assertEqual(kinds('auth_token = "' + 'abcd1234"'), ["credential"])
        # Names and placeholders are not credentials; a field named token is not either.
        self.assertEqual(kinds('{"token": "AT#SGACT"}'), [])
        self.assertEqual(kinds('{"name": "password", "capture": "pwd"}'), [])
        self.assertEqual(kinds("token: '${{ github.token }}'"), [])
        self.assertEqual(kinds("(?<pwd>[^\"]*)"), [])

    def test_allowed_findings_are_skipped(self):
        self.assertEqual(kinds("host 10.1" + ".2.3", allowed=("10.1" + ".2.3",)), [])

    def test_zip_entries_are_scanned(self):
        import zipfile
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "p.zip"
            with zipfile.ZipFile(archive, "w") as output:
                output.writestr("a.json", '{"host": "10.9' + '.8.7"}')
            texts = [text for _, text in scan.documents([archive])]
        self.assertIn('{"host": "10.9' + '.8.7"}', texts)

    def test_this_repository_is_clean(self):
        self.assertEqual(scan.main([]), 0)


class CheckerTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.pack = self.folder / "packs" / "demo"
        self.pack.mkdir(parents=True)
        self.write(self.pack / "plugin.json", {
            "id": "org.example.demo", "name": "Demo", "version": "1.0.0", "protocol_version": 1,
            "kind": "config-pack", "pack_format": 1, "content": {"previews": "previews.json"}})
        self.write(self.pack / "previews.json", {
            "version": 1,
            "previews": [{"name": "Demo line", "fields": [{"block": "demo_block"}]}],
            "blocks": [{"name": "demo_block"}]})
        self.write(self.folder / "sources.json", {"packages": [{
            "path": "packs/demo", "source_repository": {
                "url": check_repo.REPOSITORY_URL, "path": "packs/demo", "branch": "main"}}]})

    def write(self, path, document):
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

    def errors(self):
        checker = check_repo.Checker(self.folder)
        checker.run()
        return checker.errors

    def build(self):
        import build
        import subprocess
        subprocess.run(build.build_command(self.folder, self.folder), check=True,
                       capture_output=True)

    def test_a_built_repository_passes(self):
        self.build()
        self.assertEqual(self.errors(), [])

    def test_a_stale_catalog_fails(self):
        self.assertIn("plugins.json is out of date", " ".join(self.errors()))

    def test_a_changed_pack_needs_a_new_version(self):
        self.build()
        previews = json.loads((self.pack / "previews.json").read_text(encoding="utf-8"))
        previews["previews"][0]["name"] = "Demo line 2"
        self.write(self.pack / "previews.json", previews)
        self.assertIn("raise the version", " ".join(self.errors()))

    def test_a_missing_block_fails(self):
        self.write(self.pack / "previews.json", {
            "version": 1, "previews": [{"name": "Demo", "fields": [{"block": "nothing"}]}],
            "blocks": []})
        self.assertIn("missing blocks ['nothing']", " ".join(self.errors()))

    def test_a_block_placeholder_needs_a_field_of_its_name(self):
        self.write(self.pack / "previews.json", {
            "version": 1, "previews": [{"name": "Demo", "fields": [
                {"name": "key", "capture": "key"}, {"block": "x_{key}_block"}]}],
            "blocks": []})
        self.build()
        self.assertEqual(self.errors(), [])
        # The key captured only under another field name does not fill the placeholder.
        self.write(self.pack / "previews.json", {
            "version": 1, "previews": [{"name": "Demo", "fields": [
                {"name": "meaning", "capture": "key"}, {"block": "x_{key}_block"}]}],
            "blocks": []})
        self.assertIn("x_{key}_block needs a field named key", " ".join(self.errors()))

    def test_an_unlisted_pack_fails(self):
        other = self.folder / "packs" / "other"
        other.mkdir()
        shutil.copy(self.pack / "plugin.json", other / "plugin.json")
        self.assertIn("packs/other is not in sources.json", " ".join(self.errors()))

    def test_a_stray_file_fails(self):
        (self.pack / "notes.txt").write_text("x", encoding="utf-8")
        self.assertIn("notes.txt is not part of the pack content", " ".join(self.errors()))

    def test_a_process_key_fails(self):
        manifest = json.loads((self.pack / "plugin.json").read_text(encoding="utf-8"))
        manifest["executable"] = "run.exe"
        self.write(self.pack / "plugin.json", manifest)
        self.assertIn("cannot have executable", " ".join(self.errors()))

    def test_lua_files_must_match_the_load_list(self):
        manifest = json.loads((self.pack / "plugin.json").read_text(encoding="utf-8"))
        manifest["content"]["lua"] = {"folder": "lua", "load": ["a.lua"]}
        self.write(self.pack / "plugin.json", manifest)
        (self.pack / "lua").mkdir()
        (self.pack / "lua" / "a.lua").write_text("-- a", encoding="utf-8")
        (self.pack / "lua" / "b.lua").write_text("-- b", encoding="utf-8")
        self.assertIn("must list exactly the files", " ".join(self.errors()))

    def test_wrong_source_repository_fails(self):
        sources = json.loads((self.folder / "sources.json").read_text(encoding="utf-8"))
        sources["packages"][0]["source_repository"]["branch"] = "dev"
        self.write(self.folder / "sources.json", sources)
        self.assertIn("source_repository must be", " ".join(self.errors()))

    def test_duplicate_preview_names_across_packs_fail(self):
        other = self.folder / "packs" / "other"
        shutil.copytree(self.pack, other)
        manifest = json.loads((other / "plugin.json").read_text(encoding="utf-8"))
        manifest["id"] = "org.example.other"
        self.write(other / "plugin.json", manifest)
        sources = json.loads((self.folder / "sources.json").read_text(encoding="utf-8"))
        sources["packages"].append({"path": "packs/other", "source_repository": {
            "url": check_repo.REPOSITORY_URL, "path": "packs/other", "branch": "main"}})
        self.write(self.folder / "sources.json", sources)
        self.assertIn("preview 'Demo line' is also in packs/demo", " ".join(self.errors()))


if __name__ == "__main__":
    unittest.main()
