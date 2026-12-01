# CILogg plugins

The public plugin repository of [CILogg](https://github.com/dm17ryk/klogg), a log viewer for
serial and network logs. It holds configuration packs (previews, actions and automatic responses,
highlighters, predefined filters, TShark Lua dissectors) and, later, process plugins, and publishes
them as a CILogg plugin catalog.

## Use it in CILogg

1. Open **Plugins and Packs > Repositories > Add**.
2. Address: `https://raw.githubusercontent.com/dm17ryk/CiloggPlugins/main/plugins.json`,
   sign-in **none**.
3. Install a pack on the **Available** tab, then enable it on the **Installed** tab.

CILogg checks this repository for updates at startup and once a day.

## Packs

| Pack | ID | Content |
|---|---|---|
| [Modem AT commands](packs/at-commands) | `com.cilogg.at-commands` | Previews of Telit and 3GPP AT commands, responses and URCs, CME errors, final result codes and socket payloads. They match a plain AT line and a line with a `dd/mm/yyyy hh:mm:ss.mmm [RX\|TX] - ` prefix. |

## Layout

| Path | Content |
|---|---|
| `packs/<pack>/` | One configuration pack per folder: `plugin.json` (`kind: config-pack`, every file under `content`) and its content files. |
| `plugins/<plugin>/` | Process plugins (none yet). |
| `sources.json` | The packages the catalog lists. |
| `plugins.json`, `packages/` | The catalog and the package ZIPs, built from the sources. Do not edit them by hand. |
| `tools/` | The catalog build (klogg's `build_catalog.py` at a pinned revision), the repository checks and the confidential-content scan. |
| `tests/` | The CILogg install test, its cases per pack and the tool tests. |

## Contributing a pack

1. Make the pack in CILogg (**Export as Pack**) or by hand in the format of
   [docs/plugin-repositories.md](https://github.com/dm17ryk/klogg/blob/master/docs/plugin-repositories.md),
   section 4.
2. Put it in `packs/<pack>/`, add it to `sources.json`, add test cases, rebuild the catalog
   (`python tools/build.py`) and open a pull request; [CONTRIBUTING.md](CONTRIBUTING.md) has the
   steps. A changed pack needs a higher `version` in its `plugin.json`: a published version never
   changes.
3. CI validates the manifests, checks that the catalog is up to date, installs and enables every pack
   in a released CILogg, and scans for confidential content.

## Nothing confidential here

This repository is public. Do not add company protocol definitions or dissectors, real device
captures, host names, phone numbers, device identifiers (IMEI, ICCID, MAC addresses), credentials
or anything else that is not meant for everyone. Keep such packs in a private repository of your
own: CILogg supports private repositories on Azure DevOps (docs/plugin-repositories.md, section 7).

## License

GPL-3.0-or-later, like CILogg. See [LICENSE](LICENSE).
