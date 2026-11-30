# Modem AT commands

A CILogg configuration pack with JSON previews of modem AT traffic, from the public Telit AT
command references and 3GPP TS 27.007:

| Preview | Matches |
|---|---|
| Modem AT command (known) | `AT#...` / `AT+...` commands the pack describes field by field (for example `#SGACT`, `#SCFG`, `#SD`, `#SSLEN`, `+CGDCONT`, `#QSS`, `#WS46`) |
| Modem AT command (generic fallback) | any other `AT#...` / `AT+...` command: command, operation and raw arguments |
| Modem AT response / URC (known) | responses and URCs the pack describes (`+CGDCONT`, `+CGPADDR`, `+CGEV`, `#SGACT`, `#SS`, `#QSS`, `#QDNS`, ...) |
| Modem AT response / URC (generic fallback) | any other `+XXX:` / `#XXX:` line |
| Modem AT CME error | `+CME ERROR: <code>` with the code's meaning |
| Modem AT final result code | `OK`, `ERROR` |
| Modem AT socket send payload | `> [#<channel>] "<data>"` |

Every preview matches a plain line (`AT#SGACT=1,1`) and a line with a timestamp and direction
prefix (`29/11/2026 10:15:02.123 [TX] - AT#SGACT=1,1`); the prefix shows as the `header` field.

Install it from the CILogg plugin repository
`https://raw.githubusercontent.com/dm17ryk/CiloggPlugins/main/plugins.json` and enable it.
