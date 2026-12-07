"""Reelix brain CLI.

The Rust side calls this once per stage and reads a single JSON document from
stdout. Human progress goes to stderr.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .llm import LlmUnavailable


def log(msg: str) -> None:
    print(f"[brain] {msg}", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reelix_brain")
    parser.add_argument("command", choices=["plan", "assets", "voices", "finance"])
    parser.add_argument("--project", required=True)
    parser.add_argument("--kind", default="auto")
    parser.add_argument("--topic", default="")
    parser.add_argument("--style", default="finance")
    parser.add_argument("--fps", type=int, default=None)
    parser.add_argument("--no-gates", action="store_true")
    parser.add_argument("--from-file", action="store_true")
    parser.add_argument("--voice", default=None)
    parser.add_argument("--audition", action="store_true")
    args = parser.parse_args(argv)

    project = Path(args.project)
    project.mkdir(parents=True, exist_ok=True)

    try:
        if args.command == "plan":
            from .plan import plan

            result = plan(project, args)
        elif args.command == "assets":
            from .assets import build_assets

            result = build_assets(project, voice=args.voice)
        elif args.command == "voices":
            from .tts import VOICES, audition

            result = {"voices": list(VOICES)}
            if args.audition:
                paths = audition(project / "assets" / "audition")
                result["auditions"] = [
                    str(p.relative_to(project)).replace("\\", "/") for p in paths
                ]
        elif args.command == "finance":
            from .finance_cmd import finance_summary

            result = finance_summary(project, args.topic)
        else:  # pragma: no cover
            raise SystemExit(f"unknown command {args.command}")
    except LlmUnavailable as exc:
        # A missing local server is an expected state, not a crash: no traceback.
        print(f"error: {exc}", file=sys.stderr)
        return 2

    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
