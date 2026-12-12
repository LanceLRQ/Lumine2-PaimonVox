"""Command line entry point."""

import argparse
import json
from pathlib import Path

from .replay import audit
from .trace import trace_writer


def main(argv=None):
    parser = argparse.ArgumentParser(prog="paimonvox")
    commands = parser.add_subparsers(dest="command", required=True)
    replay = commands.add_parser("replay", help="audit a local JSONL trace without sending inputs")
    replay.add_argument("trace", type=Path)
    observe = commands.add_parser("observe", help="run the original client and log its actions")
    observe.add_argument("--trace", required=True, type=Path)
    observe.add_argument("client", nargs=argparse.REMAINDER)
    assist = commands.add_parser("assist", help="protect a calibrated choice in the desktop client")
    assist.add_argument("--trace", required=True, type=Path)
    assist.add_argument("--profile", required=True, type=Path)
    assist.add_argument("client", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        if args.command == "assist":
            from .director import Director
            from .driver import run
            from .games.genshin import Profile

            if args.client[:1] != ["--"]:
                parser.error("put Lumine client options after --")
            profile = Profile.load(args.profile)
            with trace_writer(args.trace) as emit:
                run(args.client[1:], Director(profile, emit), emit)
            return 0
        if args.command == "observe":
            from .lumine import observe as start_observer

            if args.client[:1] != ["--"]:
                parser.error("put Lumine client options after --")
            with trace_writer(args.trace) as emit:
                start_observer(args.client[1:], emit)
            return 0
        with args.trace.open(encoding="utf-8") as stream:
            report = audit(stream)
    except (ValueError, OSError, ImportError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(report))
    return int(bool(report["violations"]))
