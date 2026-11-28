---
name: comma-cli
description: Answer questions about driving from the comma trip archive (trips, places, distances, drive time, where the car is), tag trips business or private, renew the comma JWT.
metadata: {"openclaw": {"requires": {"bins": ["comma-cli"]}}}
---

# comma-cli

`comma-cli` keeps a local archive of every trip a comma device recorded and
answers questions about it. comma's server keeps trips for only ~3 days
without prime; the archive is the only long-term copy.

## Answer a driving question

1. If the question covers time since the last scheduled sync, run
   `comma-cli sync` first. It takes seconds and waits if a sync is running.
2. Pick the command that answers it:
   - `comma-cli trips [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--place TEXT] [--last N]`
     lists trips oldest first, with a totals line. Add `--json` to compute anything
     the text does not show.
   - `comma-cli stats --by day|week|month|place [--since/--until/--place]` gives
     trips, km and hours per group (`place` = destination).
   - `comma-cli trip <id> [--path MIN]` shows one trip: coordinates, car, and
     GPS distance and speeds read from its qlogs; `--path 1` prints a GPS point
     per minute to follow the route.
   - `comma-cli where` gives the car's last reported GPS position and its age.
   - `comma-cli status` shows token expiry, the last sync and comma's own
     last-week count next to the archive's.
3. Read the output with these meanings:
   - Times are local; distances in km come from comma's GPS distance.
   - Place names are suburb level (OpenStreetMap). `?` means the trip had no GPS fix.

Done when the answer quotes the numbers from the command output.

## Record business or private use

Each trip can carry a `business` or `private` tag with a reason. The CLI only
stores tags; deciding them is a judgement made trip by trip from what the
user has said — their standing guidance (kept in your notes) plus anything
they tell you about specific trips or periods. Never turn that guidance into
code or thresholds. Trips are referred to by number in the latest list in the
chat, or by route counter: `#ff` means trip id `000000ff` (pad the hex to 8 digits).

1. List the trips in question (`comma-cli trips --use untagged ...`).
2. For each trip, apply the user's guidance; read `comma-cli trip <id> --path 5`
   when the place names alone do not show where it went. Tag the ones the
   guidance clearly covers with `comma-cli tag business|private <id> ... --reason
   "<why>"`; leave the rest untagged and ask about them.
3. When the user corrects a tag or names a period ("Saturday was private"),
   re-tag those trips; `comma-cli tag` overwrites.
4. Done when the printed lines show the new tags; report them back briefly,
   with the questions for the trips left untagged.

`comma-cli trips --use untagged` lists what is left; `comma-cli stats --by use`
gives business km and the business-use share.

## Renew the JWT (about every 90 days)

1. Run `comma-cli auth login-url` and send the user the link.
2. The user signs in with Google; the browser ends on a page that fails to
   load at `http://localhost:7000/auth/?provider=g&code=...`. Ask for that full URL.
3. Run `comma-cli auth set-token '<url>'` (a raw token from https://jwt.comma.ai also
   works). Done when it prints the account and the new expiry date.

## Handle a failed sync

`comma-cli sync` prints `N trips synced, M failed` with one line per failed
trip, and exits with an error naming the cause when the whole sync fails.
`comma-cli status` shows the days the token has left.

- Token rejected or expiring: renew it as above, then run `comma-cli sync`.
- Other failures: run `comma-cli sync` again and read its output, which
  includes the full log with the error, fix the cause, then run `comma-cli sync`.
  Trips older than ~3 days can no longer be fetched, so act the same day.
