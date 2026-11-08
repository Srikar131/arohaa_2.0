"""Generate the Pydantic models and TypeScript types from the contract files.

Usage:
    python packages/shared-schemas/tools/generate.py          write the generated files
    python packages/shared-schemas/tools/generate.py --check  fail if committed output has drifted
"""

from __future__ import annotations

import argparse
import sys

from schema_tools.codegen import find_drift, render_all, write_all
from schema_tools.schema_ir import UnsupportedSchemaError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--check", action="store_true", help="compare instead of writing")
    arguments = parser.parse_args(argv)

    try:
        output = render_all()
    except UnsupportedSchemaError as error:
        print(f"generation failed: {error}", file=sys.stderr)
        return 1

    if arguments.check:
        problems = find_drift(output)
        if problems:
            print("generated code drift detected:", file=sys.stderr)
            for problem in problems:
                print(f"  {problem}", file=sys.stderr)
            return 1
        print(f"generated code matches the contracts ({len(output)} files)")
        return 0

    write_all(output)
    print(f"wrote {len(output)} generated files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
