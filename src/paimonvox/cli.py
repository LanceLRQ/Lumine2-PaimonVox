"""Command line entry point."""

import argparse
import json
from pathlib import Path

from .replay import audit


def main(argv=None):
    parser = argparse.ArgumentParser(prog="paimonvox")
    commands = parser.add_subparsers(dest="command", required=True)
    replay = commands.add_parser("replay", help="audit a local JSONL trace without sending inputs")
    replay.add_argument("trace", type=Path)
    args = parser.parse_args(argv)
    try:
        with args.trace.open(encoding="utf-8") as stream:
            report = audit(stream)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report))
    return int(bool(report["violations"]))
