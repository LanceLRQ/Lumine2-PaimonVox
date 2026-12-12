"""Command line entry point."""

import argparse
import json
import os
from pathlib import Path

from .replay import audit
from .trace import trace_writer


def main(argv=None):
    parser = argparse.ArgumentParser(prog="paimonvox")
    commands = parser.add_subparsers(dest="command", required=True)
    ui = commands.add_parser("ui", help="open the local control window")
    ui.add_argument("--port", type=int, default=0)
    ui.add_argument("--no-browser", action="store_true")
    replay = commands.add_parser("replay", help="audit a local JSONL trace without sending inputs")
    replay.add_argument("trace", type=Path)
    observe = commands.add_parser("observe", help="run the original client and log its actions")
    observe.add_argument("--trace", required=True, type=Path)
    observe.add_argument("client", nargs=argparse.REMAINDER)
    assist = commands.add_parser("assist", help="protect a calibrated choice in the desktop client")
    assist.add_argument("--trace", required=True, type=Path)
    assist.add_argument("--profile", required=True, type=Path)
    assist.add_argument("--endpoint", help="full visual planner /chat/completions URL")
    assist.add_argument("--model", help="visual planner model ID")
    assist.add_argument("--goal", help="goal sent with the cropped dialogue rows")
    assist.add_argument("--timeout", type=float, default=10.0, help="planner deadline in seconds")
    assist.add_argument("client", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        if args.command == "ui":
            from .desktop import serve

            if not 0 <= args.port <= 65535:
                parser.error("port must be between 0 and 65535")
            serve(port=args.port, open_browser=not args.no_browser)
            return 0
        if args.command == "assist":
            from .director import Director
            from .driver import run
            from .games.genshin import Profile

            if args.client[:1] != ["--"]:
                parser.error("put Lumine client options after --")
            from .planner import Planner

            options = (args.endpoint, args.model, args.goal)
            if any(v is not None for v in options) and not all(v and v.strip() for v in options):
                parser.error("provide --endpoint, --model and --goal together")
            profile = Profile.load(args.profile)
            with trace_writer(args.trace) as emit:
                planner = None
                if args.endpoint:
                    planner = Planner(
                        args.endpoint,
                        args.model,
                        api_key=os.environ.get("PAIMONVOX_API_KEY", ""),
                        timeout=args.timeout,
                    )
                try:
                    run(args.client[1:], Director(profile, emit, planner, args.goal or ""), emit)
                finally:
                    if planner is not None:
                        planner.close()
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
