#!/usr/bin/env python3
"""JSON CLI wrapper for the bundled PDF minifier."""

import argparse
import contextlib
import io
import json
import sys
import traceback
from pathlib import Path

import fitz

import minify_pdf


def _emit(payload: dict, exit_code: int) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return exit_code


def main(argv: list[str] | None = None) -> int:
    forwarded_args = list(sys.argv[1:] if argv is None else argv)
    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("input_pdf", nargs="?")
    options.add_argument("--output-dir", default="output")
    options.add_argument("--dry-run-pages", default="0")
    options.add_argument("--inspect", action="store_true")
    try:
        parsed, _ = options.parse_known_args(forwarded_args)
    except SystemExit as exc:
        return _emit({"err": "params.invalid", "msg": "Invalid command-line arguments"}, int(exc.code or 2))

    stdout_buffer = io.StringIO()
    stderr_buffer = io.StringIO()
    previous_argv = sys.argv
    try:
        with contextlib.redirect_stdout(stdout_buffer), contextlib.redirect_stderr(stderr_buffer):
            sys.argv = ["minify_pdf.py", *forwarded_args]
            minify_pdf.main()
    except SystemExit as exc:
        exit_code = int(exc.code or 0)
    except FileNotFoundError as exc:
        exit_code = 1
        error = {"err": "pdf.not_found", "msg": str(exc)}
    except fitz.FileDataError as exc:
        exit_code = 1
        error = {"err": "pdf.invalid", "msg": str(exc)}
    except ValueError as exc:
        parameter_error = str(exc).startswith("--")
        exit_code = 2 if parameter_error else 1
        error = {
            "err": "params.invalid" if parameter_error else "pdf.invalid",
            "msg": str(exc),
        }
    except Exception as exc:
        exit_code = 1
        error = {"err": "pdf-minify.failed", "msg": str(exc)}
        traceback.print_exc(file=sys.stderr)
    else:
        exit_code = 0
    finally:
        sys.argv = previous_argv

    logs = [line for line in stdout_buffer.getvalue().splitlines() if line.strip()]
    if exit_code == 0:
        if "--help" in forwarded_args or "-h" in forwarded_args:
            sys.stdout.write(stdout_buffer.getvalue())
            return 0
        input_path = Path(parsed.input_pdf).expanduser().resolve() if parsed.input_pdf else None
        data = {
            "input_file": str(input_path) if input_path else None,
            "source_size_bytes": input_path.stat().st_size if input_path and input_path.is_file() else None,
            "output_file": None,
            "output_size_bytes": None,
            "messages": logs,
        }
        try:
            dry_run_pages = int(parsed.dry_run_pages)
        except ValueError:
            dry_run_pages = 0
        if input_path and not parsed.inspect and dry_run_pages == 0:
            output_path = Path(parsed.output_dir).expanduser().resolve() / f"{input_path.stem}_minify.pdf"
            data["output_file"] = str(output_path)
            if output_path.is_file():
                data["output_size_bytes"] = output_path.stat().st_size
        return _emit({"err": "ok", "data": data}, 0)

    if exit_code == 2:
        detail = stderr_buffer.getvalue().strip() or stdout_buffer.getvalue().strip()
        return _emit(
            {"err": "params.invalid", "msg": detail or "Invalid command-line arguments"},
            2,
        )

    if "error" not in locals():
        error = {
            "err": "pdf-minify.failed",
            "msg": stderr_buffer.getvalue().strip() or "PDF processing failed",
        }
    if stderr_buffer.getvalue():
        sys.stderr.write(stderr_buffer.getvalue())
    return _emit(error, 1)


if __name__ == "__main__":
    raise SystemExit(main())
