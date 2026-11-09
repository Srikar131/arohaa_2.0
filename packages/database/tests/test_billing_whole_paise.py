"""P0-B3 acceptance test 12: no float conversion anywhere in money handling.

Reads the billing Lua scripts and Python modules. Runs without the stack. A failing scanner would
be useless, so the scanners are tested against deliberately bad code first.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from billing.money import PULSE_SECONDS, billed_pulses, charge_paise

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
BILLING_DIRECTORY = PACKAGE_ROOT / "billing"
LUA_DIRECTORY = PACKAGE_ROOT / "redis_lua"
MIGRATION = PACKAGE_ROOT / "migrations" / "001_init_arohha_schema.sql"

FORBIDDEN_CALLS = {"float", "round", "Decimal", "Fraction"}


def python_violations(source: str, filename: str) -> list[str]:
    tree = ast.parse(source, filename=filename)
    problems: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            problems.append(f"{filename}:{node.lineno}: float literal {node.value}")
        elif (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)) or (
            isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Div)
        ):
            problems.append(f"{filename}:{node.lineno}: true division")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_CALLS:
            problems.append(f"{filename}:{node.lineno}: use of {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in {"total_seconds", "timestamp"}:
            # Both return a float, and answered time feeds the bill.
            problems.append(f"{filename}:{node.lineno}: .{node.attr}() returns a float")
        elif isinstance(node, ast.ImportFrom) and node.module in {"decimal", "fractions"}:
            problems.append(f"{filename}:{node.lineno}: import of {node.module}")
    return problems


def lua_code_without_comments(source: str) -> str:
    return "\n".join(line.split("--", 1)[0] for line in source.splitlines())


LUA_FORBIDDEN_PATTERNS = {
    "division": re.compile(r"/"),
    "math library": re.compile(r"\bmath\."),
    "fractional number literal": re.compile(r"\b\d+\.\d+\b"),
    "float format": re.compile(r"%\.?\d*[feEgG]"),
    "tostring": re.compile(r"\btostring\("),
}


def lua_violations(source: str, filename: str) -> list[str]:
    code = lua_code_without_comments(source)
    return [f"{filename}: {name}" for name, pattern in LUA_FORBIDDEN_PATTERNS.items() if pattern.search(code)]


def test_python_scanner_catches_float_handling() -> None:
    bad = "x = 1.5\ny = float(a)\nz = a / b\nw = round(a)\nv = delta.total_seconds()\nfrom decimal import Decimal\n"
    found = python_violations(bad, "bad.py")
    assert len(found) >= 6, found


def test_lua_scanner_catches_float_handling() -> None:
    assert lua_violations("local x = a / 2", "bad.lua")
    assert lua_violations("local x = math.ceil(a)", "bad.lua")
    assert lua_violations("local x = 1.5", "bad.lua")
    assert lua_violations("local x = string.format('%.2f', a)", "bad.lua")
    assert lua_violations("local x = tostring(a)", "bad.lua")
    assert not lua_violations("local x = a + 1 -- comments may mention a / b or 1.5", "ok.lua")


def test_billing_python_modules_contain_no_float_handling() -> None:
    files = sorted(BILLING_DIRECTORY.glob("*.py"))
    assert len(files) >= 8
    problems = [
        problem
        for path in files
        for problem in python_violations(path.read_text(encoding="utf-8"), path.name)
    ]
    print(f"\nbilling Python modules scanned: {len(files)}, violations: {len(problems)}")
    assert problems == []


def test_lua_scripts_contain_no_float_handling() -> None:
    files = sorted(LUA_DIRECTORY.glob("*.lua"))
    assert len(files) >= 7
    problems = [
        problem for path in files for problem in lua_violations(path.read_text(encoding="utf-8"), path.name)
    ]
    print(f"\nLua scripts scanned: {len(files)}, violations: {len(problems)}")
    assert problems == []


def test_billing_sql_never_uses_a_float_returning_clock_function() -> None:
    """``date_part`` returns double precision. ``EXTRACT`` is numeric on PostgreSQL 14 and later."""
    offenders = [
        path.name
        for path in sorted(BILLING_DIRECTORY.glob("*.py"))
        if "date_part" in path.read_text(encoding="utf-8").lower()
    ]
    assert offenders == []


def test_migration_declares_no_float_or_money_type_columns() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    without_comments = "\n".join(line.split("--", 1)[0] for line in sql.splitlines())
    # Types are written in upper case in this file. Prose about money in table comments is lower case.
    assert not re.search(r"\b(FLOAT\d?|DOUBLE PRECISION|REAL|MONEY)\b", without_comments)


def test_billed_pulses_rule() -> None:
    assert PULSE_SECONDS == 30
    cases = [
        (0, 5, 0),
        (1, 5, 1),
        (29, 5, 1),
        (30, 5, 1),
        (31, 5, 2),
        (48, 5, 2),
        (60, 5, 2),
        (61, 5, 3),
        (120, 2, 2),
        (0, 0, 0),
    ]
    for answered, reserved, expected in cases:
        result = billed_pulses(answered, reserved)
        assert result == expected, (answered, reserved)
        assert isinstance(result, int)


def test_charges_are_whole_paise() -> None:
    assert charge_paise(2, 300) == 600
    assert isinstance(charge_paise(3, 225), int)
    assert charge_paise(3, 225) == 675
