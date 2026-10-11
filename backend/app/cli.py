"""Command-line entry point.

    python -m app analyze <path> [--json] [--exclude PATTERN ...]
    python -m app serve [--host 127.0.0.1] [--port 8000] [--reload]
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from app import __version__
from app.core.config import get_settings
from app.core.exceptions import TraceError
from app.core.logging import configure_logging
from app.models.analysis import AnalysisResult
from app.services.analysis_service import AnalysisService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app", description="TRACE — AI Codebase Detective")
    parser.add_argument("--version", action="version", version=f"TRACE {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    analyze = commands.add_parser("analyze", help="Analyze a local repository and print a summary.")
    analyze.add_argument("path", help="Absolute path of the repository to analyze.")
    analyze.add_argument("--json", action="store_true", help="Print the full analysis as JSON.")
    analyze.add_argument("--exclude", action="append", default=[], metavar="PATTERN",
                         help="Extra glob pattern to exclude (repeatable).")

    serve = commands.add_parser("serve", help="Start the HTTP API server.")
    serve.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1, local only).")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true", help="Restart on code changes (development).")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    # Repository paths may contain characters the console encoding cannot show.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    args = build_parser().parse_args(argv)
    if args.command == "serve":
        return _serve(args.host, args.port, args.reload)

    settings = get_settings()
    configure_logging(settings)
    try:
        result = AnalysisService(settings).analyze(args.path, exclude=args.exclude)
    except TraceError as exc:
        print(f"error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 2

    print(result.model_dump_json(indent=2) if args.json else format_summary(result))
    return 0


def _serve(host: str, port: int, reload: bool) -> int:
    import uvicorn
    from pathlib import Path

    # Watch only TRACE's own code: polling every file under .venv costs a CPU core.
    reload_dirs = [str(Path(__file__).resolve().parent)] if reload else None
    uvicorn.run("app.main:app", host=host, port=port, reload=reload, reload_dirs=reload_dirs)
    return 0


def format_summary(result: AnalysisResult) -> str:
    repo, stats = result.repository, result.statistics
    lines = [
        f"Repository Statistics - {repo.name}",
        f"Path:         {repo.path}",
        "",
        f"Files:        {repo.total_files:,}",
        f"Source Files: {repo.source_files:,}",
        f"Lines:        {repo.total_lines:,} ({repo.source_lines:,} in source files)",
        f"Size:         {_human_size(repo.total_size_bytes)}",
        f"Skipped:      {repo.skipped_count:,}",
        "",
        "Languages (source files):",
    ]
    lines += [f"  {name:<14} {lang.files:>6,} files {lang.lines:>9,} lines" for name, lang in result.languages.items()]
    lines += ["", "Largest files:"]
    lines += [f"  {_human_size(f.size_bytes):>9}  {f.path}" for f in stats.largest_files]
    imports = stats.imports
    lines += [
        "",
        f"Imports: {imports.total:,} total - {imports.internal:,} internal, "
        f"{imports.external:,} external, {imports.unresolved:,} unresolved",
        f"Relationships: {stats.relationship_count:,}",
    ]
    if stats.most_imported_files:
        lines.append("Most imported:")
        lines += [f"  {h.imported_by:>4} <- {h.path}" for h in stats.most_imported_files]
    symbols = stats.symbols
    lines += ["", f"Symbols: {symbols.total:,}"]
    lines += [f"  {kind:<14} {count:>6,}" for kind, count in symbols.by_type.items()]
    if symbols.files_by_status:
        lines.append("Parsed files: " + ", ".join(f"{count:,} {status}" for status, count in symbols.files_by_status.items()))
    calls = symbols.calls
    lines += [
        "Relationships by type: " + ", ".join(f"{kind} {count:,}" for kind, count in stats.relationships_by_type.items()),
        f"Calls: {calls.total:,} edges from {symbols.call_sites:,} call sites - {calls.internal:,} internal, "
        f"{calls.external:,} external, {calls.unresolved:,} unresolved",
    ]
    if symbols.most_called:
        lines.append("Most called:")
        lines += [f"  {h.count:>4} <- {h.qualified_name} ({h.file_path})" for h in symbols.most_called]
    if symbols.most_complex:
        lines.append("Most complex:")
        lines += [
            f"  {h.cyclomatic_complexity:>4}    {h.qualified_name} ({h.file_path}, {h.line_count} lines)"
            for h in symbols.most_complex
        ]
    if stats.skipped_by_reason:
        lines += ["", "Skipped by reason:"]
        lines += [f"  {reason:<18} {count:,}" for reason, count in stats.skipped_by_reason.items()]
    for warning in result.metadata.warnings:
        lines += ["", f"WARNING: {warning}"]
    lines += ["", f"Analyzed in {result.metadata.duration_ms:,.0f} ms"]
    return "\n".join(lines)


def _human_size(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"
