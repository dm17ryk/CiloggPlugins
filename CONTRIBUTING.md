# Contributing

Every change goes through a pull request to `main`; CI must pass and a review is needed.

## Add or change a pack

1. Put the pack in `packs/<pack>/`: `plugin.json` with `kind: config-pack`, `pack_format: 1` and
   every file under `content`, plus the content files (the formats are in
   [docs/plugin-repositories.md](https://github.com/dm17ryk/klogg/blob/master/docs/plugin-repositories.md),
   section 4.1). Use a reverse-domain `id` and Semantic Versioning. Packs may also carry a
   `README.md` and a `LICENSE`; any other file must be part of the content.
2. A new pack: add it to `sources.json` with `os` and `arch` `any` and
   `source_repository` `{"url": "https://github.com/dm17ryk/CiloggPlugins", "path": "packs/<pack>", "branch": "main"}`.
   A changed pack: raise `version` in its `plugin.json`. A published version never changes.
3. Add `tests/cases/<id>.json`: lines the pack's previews must decode, and the field values
   CILogg must show for them (see the existing file). Use made-up or documentation values only.
4. Rebuild and check:

   ```
   python tools/build.py
   python tools/check_repo.py
   python tools/scan_confidential.py
   python -m unittest discover -s tests -p "test_*.py"
   python tests/install_packs.py --cilogg <path to cilogg.exe>
   ```

   `install_packs.py` starts a private copy of CILogg offscreen with its own settings, installs
   every package ZIP, enables it and decodes its cases. A CILogg you are running is not touched.
   Packs with Lua also need `--tshark` and `--text2pcap`.
5. Commit the pack, `sources.json`, `plugins.json` and the new ZIP in `packages/`. Old ZIPs stay:
   they are published versions.

Preview names must be unique across all packs: CILogg refuses to enable a pack whose preview name
another enabled pack uses.

## Nothing confidential

This repository is public. `tools/scan_confidential.py` fails CI on private protocol, product,
company and host names, phone numbers, IMEI, ICCID and MAC values, IP addresses outside the
documentation ranges (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24), e-mail addresses and
credentials. Use documentation values in examples. A finding that is not confidential can be added
to `tools/confidential_allow.txt` with a comment saying why. The protected names are in
`tools/confidential_terms.txt` as hashes; add one with `python tools/scan_confidential.py --hash TERM`.

## Tools and CI

- `tools/build_catalog.py` is dm17ryk/klogg `scripts/plugins/build_catalog.py` at the revision in
  `tools/KLOGG_REVISION`, unchanged; CI compares the two. To move to a newer builder, change the
  revision, download the file from that revision and rebuild.
- `.github/workflows/ci.yml` names the released CILogg the packs are installed in
  (`CILOGG_RELEASE`). Raise it when a pack needs a newer CILogg, and set the pack's
  `min_host_version` to match.
