"""Command-line interface for the pipeline and local API."""

from __future__ import annotations

import argparse
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(prog="stocklens")
    parser.add_argument("command", choices=("profile", "run", "serve"))
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--baseline-only", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.command == "profile":
        import json

        from stocklens.data import read_sources
        from stocklens.pipeline import source_profile

        report = source_profile(read_sources(args.root / "data"), args.root / "data")
        print(json.dumps(report, indent=2))
    elif args.command == "run":
        from stocklens.pipeline import run_pipeline

        output = run_pipeline(args.root.resolve(), baseline_only=args.baseline_only)
        print(f"StockLens output: {output}")
        print(f"Submission: {output / 'submission.csv'}")
    else:
        import os

        import uvicorn

        os.environ["STOCKLENS_ROOT"] = str(args.root.resolve())
        uvicorn.run("stocklens.api:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
