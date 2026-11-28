"""comma-cli: archive comma connect trips locally and answer questions about them."""

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from . import __version__, archive, auth, config, sync, token
from .api import AuthError, CommaApi
from .geocode import Geocoder

RENEW_HINT = ("Renew it: open the URL from `comma-cli auth login-url`, sign in with Google, "
              "then run `comma-cli auth set-token '<the localhost:7000 URL the browser ends on>'`.")


def fmt_trip(t: dict) -> str:
    start = t["start"].strftime("%Y-%m-%d %a %H:%M") if t["start"] else "?"
    end = t["end"].strftime("%H:%M") if t["end"] else "?"
    use = f"  {t['use']}" + (f": {t['reason']}" if t["reason"] else "") if t["use"] else ""
    return (f"{start}–{end}  {t['minutes'] or 0:5.1f} min  {t['km'] or 0:6.1f} km  "
            f"{t['from'] or '?'} → {t['to'] or '?'}  [{t['id']}]{use}")


def _totals(rows: list) -> str:
    km = sum(t["km"] or 0 for t in rows)
    hours = sum(t["minutes"] or 0 for t in rows) / 60
    return f"{len(rows)} trips, {km:.1f} km, {hours:.1f} h"


def _filtered(args) -> list:
    rows = archive.trips()
    if args.since:
        rows = [t for t in rows if t["start"] and t["start"].date() >= args.since]
    if args.until:
        rows = [t for t in rows if t["start"] and t["start"].date() <= args.until]
    if getattr(args, "place", None):
        needle = args.place.lower()
        rows = [t for t in rows if needle in t["from"].lower() or needle in t["to"].lower()]
    if getattr(args, "use", None):
        wanted = None if args.use == "untagged" else args.use
        rows = [t for t in rows if t["use"] == wanted]
    return rows


def cmd_trips(args) -> None:
    rows = _filtered(args)
    if args.last:
        rows = rows[-args.last:]
    if args.json:
        print(json.dumps([archive.as_json(t) for t in rows], indent=2))
        return
    for t in rows:
        print(fmt_trip(t))
    print(f"-- {_totals(rows)}")


def cmd_trip(args) -> None:
    from . import qlog  # loading the capnp schema takes a moment

    t = archive.find(args.id)
    points = qlog.gps(t["folder"])  # read from the qlogs on demand
    gps = qlog.gps_stats(points)
    if args.json:
        print(json.dumps({**archive.as_json(t), "gps": gps}, indent=2))
        return
    r = t["raw"]
    print(fmt_trip(t))
    print(f"route {t['route']}  device {t['device']}")
    print(f"start {r.get('start_lat')}, {r.get('start_lng')}  end {r.get('end_lat')}, {r.get('end_lng')}")
    print(f"car {r.get('platform', '')}  openpilot {r.get('version', '')}  "
          f"segments {(r.get('maxqlog') if r.get('maxqlog') is not None else -1) + 1}  "
          f"{'complete' if t['complete'] else 'INCOMPLETE'}")
    print(f"GPS {gps['points']} points, {gps['km']} km; max {gps['max_kmh']} km/h, "
          f"moving avg {gps['moving_avg_kmh']} km/h")
    if args.path:
        step, next_t = args.path * 60, 0
        for p in points:
            if p["t"] >= next_t:
                print(f"  +{p['t'] / 60:5.1f} min  {p['lat']:.5f}, {p['lng']:.5f}  {p['speed'] * 3.6:.0f} km/h")
                next_t = p["t"] + step


def _group_key(t: dict, by: str) -> str:
    d = t["start"].date()
    if by == "day":
        return f"{d.isoformat()} {d:%a}"
    if by == "week":
        return f"week of {(d - timedelta(days=d.weekday())).isoformat()}"
    if by == "month":
        return d.strftime("%Y-%m")
    if by == "use":
        return t["use"] or "untagged"
    return t["to"] or "?"


def cmd_stats(args) -> None:
    groups = defaultdict(list)
    for t in _filtered(args):
        if t["start"]:
            groups[_group_key(t, args.by)].append(t)
    if args.by == "place":
        keys = sorted(groups, key=lambda k: (-len(groups[k]), k))
    else:
        keys = sorted(groups)
    width = max((len(k) for k in keys), default=0)
    for k in keys:
        print(f"{k:<{width}}  {_totals(groups[k])}")
    rows = [t for k in keys for t in groups[k]]
    note = ""
    if args.by == "place":
        note = " (grouped by destination)"
    elif args.by == "use":
        total_km = sum(t["km"] or 0 for t in rows)
        business_km = sum(t["km"] or 0 for t in groups.get("business", []))
        if total_km:
            note = f", business use {100 * business_km / total_km:.0f}% of km"
    print(f"-- {_totals(rows)}{note}")


def cmd_tag(args) -> None:
    use = None if args.use == "clear" else args.use
    reason = (args.reason or "") if use else ""
    trips = [archive.find(key) for key in args.ids]  # all ids must resolve before any write
    for t in trips:
        archive.set_use(t, use, reason)
        t.update(use=use, reason=reason)
        print(fmt_trip(t))


def cmd_where(args) -> None:
    api = CommaApi(token.get())
    geocoder = Geocoder()
    for device in api.devices():
        name = device.get("alias") or device["dongle_id"]
        try:
            loc = api.location(device["dongle_id"])
        except Exception as e:
            print(f"{name}: location unavailable ({e})")
            continue
        when = archive.local(loc.get("time"))
        place = geocoder.reverse(loc.get("lat"), loc.get("lng")) or "unknown place"
        age = archive.now() - when if when else None
        ago = f", {age.days}d {age.seconds // 3600}h {age.seconds % 3600 // 60}m ago" if age else ""
        print(f"{name}: {place} ({loc.get('lat')}, {loc.get('lng')}) "
              f"at {when:%Y-%m-%d %a %H:%M}{ago}" if when else f"{name}: {place}")


def _dir_size(path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        total += sum(os.path.getsize(os.path.join(root, f)) for f in files)
    return total


def cmd_status(args) -> None:
    jwt = token.get()
    me = auth.fetch_me(jwt) if jwt else None
    print(f"account: {(me or {}).get('email') or 'TOKEN MISSING OR REJECTED'}")
    exp = token.expiry(jwt)
    if exp:
        print(f"token expires {exp:%Y-%m-%d} ({token.days_left(jwt)} days left)")

    if config.LAST_SYNC_PATH.exists():
        last = json.loads(config.LAST_SYNC_PATH.read_text())
        when = archive.local(last["at"] * 1000).strftime("%Y-%m-%d %H:%M")
        if last.get("error"):
            outcome = f"FAILED: {last['error']}"
        else:
            outcome = f"{last.get('synced', 0)} trips synced, {len(last.get('failed', []))} failed"
        print(f"last sync {when}: {outcome}")
    else:
        print("last sync: never")

    rows = archive.trips()
    print(f"archive {config.DATA_DIR} ({_dir_size(config.DATA_DIR) / 1e9:.1f} GB): {len(rows)} trips"
          + (f" since {rows[0]['start']:%Y-%m-%d}" if rows and rows[0]["start"] else ""))
    if rows:
        print(f"latest: {fmt_trip(rows[-1])}")

    if me:
        week_start = archive.now() - timedelta(days=7)
        week = [t for t in rows if t["start"] and t["start"] >= week_start]
        try:
            api = CommaApi(jwt)
            for device in api.devices():
                w = api.stats(device["dongle_id"]).get("week", {})
                print(f"comma's own count for the last week: {w.get('routes')} trips, "
                      f"{(w.get('distance') or 0) * archive.MI_TO_KM:.1f} km; "
                      f"archive: {len(week)} trips, {sum(t['km'] or 0 for t in week):.1f} km")
        except Exception as e:
            print(f"comma stats unavailable: {e}")


def cmd_sync(args) -> None:
    sync.setup_logging(stderr=True)
    result = sync.run()
    print(f"{result['synced']} trips synced, {len(result['failed'])} failed")
    for f in result["failed"]:
        print(f"  {f}")


def cmd_login_url(args) -> None:
    print(auth.login_url())


def cmd_set_token(args) -> None:
    value = sys.stdin.read() if args.value == "-" else args.value
    me = auth.set_token(value)
    jwt = token.get()
    print(f"token saved for {me.get('email') or me.get('id')}, "
          f"expires {token.expiry(jwt):%Y-%m-%d} ({token.days_left(jwt)} days)")


def cmd_config_show(args) -> None:
    exists = config.CONFIG_PATH.exists()
    print(f"config file: {config.CONFIG_PATH}" + ("" if exists else " (none yet)"))
    source = "default" if config.DATA_DIR_SOURCE == "default" else f"from {config.DATA_DIR_SOURCE}"
    print(f"data dir: {config.DATA_DIR} ({source})")


def cmd_config_data_dir(args) -> None:
    if args.unset and args.path:
        raise SystemExit("comma-cli: give a path or --unset, not both")
    if not args.unset and args.path is None:
        print(config.DATA_DIR)
        return
    settings = config.load_settings()
    if args.unset:
        settings.pop("data_dir", None)
        config.save_settings(settings)
        print(f"data_dir removed from {config.CONFIG_PATH}; the default {config.default_data_dir()} applies")
    else:
        path = Path(args.path).expanduser().resolve()
        if path.exists() and not path.is_dir():
            raise SystemExit(f"comma-cli: {path} is not a directory")
        settings["data_dir"] = str(path)
        config.save_settings(settings)
        print(f"data dir set to {path} in {config.CONFIG_PATH}")
        if not path.exists():
            print("it does not exist yet; the next sync creates it")
        old = config.DATA_DIR.resolve()
        if path != old and old.is_dir() and any(old.iterdir()):
            print(f"the archive in {config.DATA_DIR} is not moved; move its folders there yourself")
    if os.environ.get("COMMA_CLI_DATA_DIR"):
        print("note: COMMA_CLI_DATA_DIR is set in this environment and overrides the config file")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="comma-cli", description="Archive comma connect trips locally and query them.")
    parser.add_argument("--version", action="version", version=f"comma-cli {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def date_filters(p):
        p.add_argument("--since", type=date.fromisoformat, help="YYYY-MM-DD, local date, inclusive")
        p.add_argument("--until", type=date.fromisoformat, help="YYYY-MM-DD, local date, inclusive")
        p.add_argument("--place", help="substring of the start or end place name")
        p.add_argument("--use", choices=(*archive.USES, "untagged"), help="only trips tagged so")

    p = sub.add_parser("trips", help="list trips, oldest first")
    date_filters(p)
    p.add_argument("--last", type=int, help="only the last N trips")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=cmd_trips)

    p = sub.add_parser("trip", help="details of one trip")
    p.add_argument("id", help="any unique part of the trip id, e.g. 0000002a")
    p.add_argument("--path", type=float, metavar="MIN", help="print a GPS point every MIN minutes")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=cmd_trip)

    p = sub.add_parser("stats", help="totals grouped by day, week, month, destination or use")
    p.add_argument("--by", choices=("day", "week", "month", "place", "use"), default="month")
    date_filters(p)
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("tag", help="record whether trips were business or private")
    p.add_argument("use", choices=(*archive.USES, "clear"))
    p.add_argument("ids", nargs="+", help="any unique part of each trip id")
    p.add_argument("--reason", help="what the trip was for, e.g. the client or site visited")
    p.set_defaults(func=cmd_tag)

    sub.add_parser("where", help="where the car last reported its GPS position").set_defaults(func=cmd_where)
    sub.add_parser("status", help="token, last sync, archive, comma's own counts").set_defaults(func=cmd_status)
    sub.add_parser("sync", help="sync now").set_defaults(func=cmd_sync)

    p = sub.add_parser("auth", help="manage the comma JWT")
    auth_sub = p.add_subparsers(dest="auth_cmd", required=True)
    auth_sub.add_parser("login-url", help="Google sign-in link for a new JWT").set_defaults(func=cmd_login_url)
    p = auth_sub.add_parser("set-token", help="store a new JWT in the keyring")
    p.add_argument("value", help="the localhost:7000 URL after sign-in, a raw JWT, or - for stdin")
    p.set_defaults(func=cmd_set_token)

    p = sub.add_parser("config", help="settings kept in ~/.config/comma-cli/config.json")
    config_sub = p.add_subparsers(dest="config_cmd", required=True)
    config_sub.add_parser("show", help="the config file and the archive directory in use").set_defaults(
        func=cmd_config_show)
    p = config_sub.add_parser("data-dir", help="print or set the archive directory")
    p.add_argument("path", nargs="?", help="new archive directory; omit to print the current one")
    p.add_argument("--unset", action="store_true", help="remove the setting and use the default again")
    p.set_defaults(func=cmd_config_data_dir)

    args = parser.parse_args()
    try:
        args.func(args)
    except AuthError as e:
        raise SystemExit(f"comma-cli: {e}. {RENEW_HINT}")
    except BrokenPipeError:
        sys.stderr.close()
