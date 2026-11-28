# comma-cli

[![tests](https://github.com/hannnnn-l/comma-cli/actions/workflows/tests.yml/badge.svg)](https://github.com/hannnnn-l/comma-cli/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

**Keep every trip your [comma](https://comma.ai) device records, and ask questions about your driving from the command line.**

Without comma prime, comma's servers keep your routes for only about three days. `comma-cli sync` copies each trip's metadata and qlogs to your own disk before they expire, so your driving history keeps growing long after comma has deleted its copy. Then you can list trips, total distances and drive time, follow a trip's GPS track, see where the car is, and tag trips as business or private for a logbook.

```console
$ comma-cli trips --since 2026-09-29
2026-09-29 Tue 08:02–08:31   29.0 min    14.2 km  Glebe, Sydney → Newtown, Sydney  [00000029--5f1e9c3b7d]
2026-09-30 Wed 13:20–13:39   19.5 min     8.0 km  Newtown, Sydney → Glebe, Sydney  [0000002a--5f1e9c3b7d]
-- 2 trips, 22.2 km, 0.8 h

$ comma-cli stats --by use
business  12 trips, 184.3 km, 4.1 h
private   31 trips, 402.9 km, 9.6 h
-- 43 trips, 587.2 km, 13.7 h, business use 31% of km
```

## Features

- **Long-term archive**: trip metadata and qlogs (a few MB per trip) for every route, kept forever on your machine.
- **Trip queries**: list and filter by date, place or count, with totals; `--json` for scripts.
- **Statistics**: trips, km and hours per day, week, month, destination or use.
- **GPS tracks**: read a trip's path and speeds straight from its qlogs.
- **Where's the car**: the last position your device reported.
- **Logbook tagging**: mark trips business or private with a reason, and get the business-use share of km.
- **Place names**: trip start and end reverse-geocoded to suburb level with OpenStreetMap.
- **Unattended**: one cron line keeps the archive current; failed trips retry on the next run.

## Install

```bash
uv tool install git+https://github.com/hannnnn-l/comma-cli
# or
pipx install git+https://github.com/hannnnn-l/comma-cli
```

Requires Python 3.11+ and a comma device (comma 3/3X) paired to your comma connect account. Qlog parsing targets openpilot 0.11.

## Quick start

```bash
# 1. Sign in (opens a Google sign-in link; see below)
comma-cli auth login-url

# 2. Paste back the URL the browser ends on
comma-cli auth set-token 'http://localhost:7000/auth/?provider=g&code=...'

# 3. Fetch your recent trips
comma-cli sync

# 4. Look at them
comma-cli trips
comma-cli status
```

### Signing in

`comma-cli auth login-url` prints a Google sign-in link for comma connect. After you sign in, comma redirects the browser to `http://localhost:7000/auth/?provider=g&code=…`. **That page fails to load, and that's expected**: nothing listens there. Copy the full URL from the address bar and pass it to `comma-cli auth set-token`. The one-time code in it is exchanged for a comma JWT, checked against the API, and stored in your system keyring.

You can also paste a raw token from [jwt.comma.ai](https://jwt.comma.ai) (`comma-cli auth set-token -` reads it from stdin). Tokens last about 90 days; `comma-cli status` shows how many days are left.

## Usage

```bash
comma-cli sync                          # fetch new trips now
comma-cli trips --since 2026-09-01      # list trips (also --until, --place TEXT, --last N, --json)
comma-cli trip 0000002a --path 2        # one trip, with a GPS point every 2 minutes from its qlogs
comma-cli stats --by week               # totals per day | week | month | place | use
comma-cli where                         # the car's last reported position
comma-cli status                        # account, token expiry, last sync, archive size
```

Times are shown in local time and distances in km, from comma's GPS distance.

### Business and private trips

```bash
comma-cli tag business 0000002a 0000002b --reason "client site visit"
comma-cli tag private 0000002c
comma-cli tag clear 0000002c            # remove the tag
comma-cli trips --use untagged          # what still needs a tag (also --use business|private)
comma-cli stats --by use                # km per use and the business-use share
```

Tags are your own input, stored next to each trip, and never touched by `sync`. Back them up with the rest of the archive.

### Keep it in sync

comma deletes trips after about three days, so run `sync` at least once a day, for example with cron:

```cron
0 21 * * * comma-cli sync
```

`sync` prints how many trips were synced and one line per failed trip. Failed trips are retried on the next run, and the command exits non-zero when the whole sync fails (for example, an expired token). A detailed log goes to `sync.log` in the archive directory. Alerting is up to you: check the exit code, or `comma-cli status` for the token's remaining days.

## How a sync works

1. Lists the devices on your account and their routes from the last 7 days, using the same endpoint as connect.comma.ai.
2. Downloads each new trip's qlogs. comma rate-limits this to 5 trips a minute, and comma-cli waits it out. A trip that was still uploading is fetched again once more segments arrive.
3. Reverse-geocodes each trip's start and end with OpenStreetMap Nominatim (1 request per second, cached).

One failed trip doesn't stop the others, and a lock file keeps two syncs from running at once.

## Your data

The archive lives in `~/.local/share/comma-cli/` by default (`$XDG_DATA_HOME/comma-cli`), with one folder per trip:

| File | Content |
|---|---|
| `route.json` | Trip metadata from comma: times, distance, start and end, car, openpilot version |
| `qlogs/` | One compressed qlog per one-minute segment |
| `files.json` | Manifest of downloaded files |
| `.complete` | Marks that every file comma listed was downloaded |
| `locations.json` | Start and end place names |
| `use.json` | Your business/private tag and reason |

Plus `sync.log`, `.last_sync.json`, `.geocode_cache.json` and `.sync.lock` at the top level.

Expect roughly 6–7 GB a year for a daily driver. The qlogs are the only part that can't be rebuilt once comma has deleted its copy, so **back the directory up**.

## Configuration

```bash
comma-cli config show                   # config file, archive directory and where it comes from
comma-cli config data-dir /srv/comma    # keep the archive somewhere else (an existing archive is not moved)
comma-cli config data-dir --unset       # back to the default
```

The config file is `~/.config/comma-cli/config.json` (`$XDG_CONFIG_HOME/comma-cli`). Everything else is optional, via environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `COMMA_CLI_DATA_DIR` | config file, else `~/.local/share/comma-cli` | Archive location (overrides the config file) |
| `COMMA_CLI_CONFIG_DIR` | `~/.config/comma-cli` | Config file location |
| `COMMA_CLI_TZ` | system time zone | IANA time zone for displayed times |
| `COMMA_CLI_LOOKBACK_DAYS` | `7` | How far back each sync looks |
| `COMMA_CLI_FILE_TYPES` | `qlogs` | Also `qcameras`, `logs`, `cameras`, `dcameras`, `ecameras` (the last four are GBs per trip) |
| `COMMA_CLI_NOMINATIM_URL` | public Nominatim | Your own Nominatim instance; an empty string turns geocoding off |
| `COMMA_JWT` | — | Token override, e.g. for CI |

### Servers without a desktop keyring

On headless machines the system keyring is often missing or locked. Install a file-based backend:

```bash
uv tool install git+https://github.com/hannnnn-l/comma-cli --with keyrings.alt
```

and select it in `~/.config/python_keyring/keyringrc.cfg`:

```ini
[backend]
default-keyring=keyrings.alt.file.PlaintextKeyring
```

The token is then stored base64-encoded but **not encrypted**, in a file only your user can read. Alternatively, set `COMMA_JWT`.

## Privacy

- Your comma token is sent only to `api.comma.ai`. File downloads use comma's pre-signed URLs and carry no token.
- Trip start and end coordinates are sent to OpenStreetMap's public Nominatim server to look up place names. Point `COMMA_CLI_NOMINATIM_URL` at your own instance, or set it to an empty string to turn geocoding off.
- Everything else stays on your machine.

## Use with AI agents

[`skills/comma-cli/SKILL.md`](skills/comma-cli/SKILL.md) is an agent skill that teaches an agent ([OpenClaw](https://openclaw.ai), Claude Code and others that read `SKILL.md`) to answer driving questions, tag trips and renew the token with comma-cli. Copy or link the folder into your agent's skills directory.

## Development

```bash
git clone https://github.com/hannnnn-l/comma-cli
cd comma-cli
uv sync
uv run pytest
```

The tests run offline against synthetic trips and qlogs. CI runs them on Python 3.11 to 3.13.

Issues and pull requests are welcome; please add tests for new behaviour.

## Credits

The Cap'n Proto schemas in `comma_cli/cereal/` come from openpilot's [cereal](https://github.com/commaai/openpilot/tree/master/cereal), © Comma.ai, Inc., under the MIT license (see [`comma_cli/cereal/LICENSE`](comma_cli/cereal/LICENSE)). The Google OAuth client ID is the public one openpilot's `tools/lib/auth.py` uses.

comma-cli is an independent project, not affiliated with or endorsed by comma.ai. It uses comma connect's API, including endpoints that aren't publicly documented and may change.

## License

[MIT](LICENSE)
