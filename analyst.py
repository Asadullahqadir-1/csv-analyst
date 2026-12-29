"""Usage: python analyst.py sales.csv "Average order value by city, highest first" [--save result.csv] [--bars] [--share]
       python analyst.py sales.csv "..." --keep plan.json      keeps the plan
       python analyst.py new-sales.csv --again plan.json       runs it again; needs no model
       python analyst.py sales.csv --problems      lists repeated rows, gaps and odd values
       python analyst.py sales.csv --columns       lists the columns and what is in them"""
import csv
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from llm import ask_json, run_cli


class Filter(BaseModel):
    column: str
    test: Literal["equals", "not_equals", "contains", "greater", "less", "at_least", "at_most", "empty", "filled"]
    value: str = ""


class Plan(BaseModel):
    filters: list[Filter] = []
    group_by: str | None = None
    period: Literal["day", "week", "month", "quarter", "year"] = "day"  # shortens dates when grouping by a date column
    calculate: Literal["count", "distinct", "sum", "average", "median", "min", "max"]
    column: str | None = None
    order: Literal["highest", "lowest", "none"] = "none"
    limit: int | None = None


MONEY = r"(?:Rs\.?|PKR|USD|EUR|GBP|[$€£₹])"


def number(text: str) -> float | None:
    """Read numbers the way people write them: 1,200 or $1,200.50 or Rs 500 or 25% or (300) for minus 300."""
    text = text.strip()
    minus = text.startswith("(") and text.endswith(")")
    if minus:
        text = text[1:-1]
    text = re.sub(rf"^([+-]?)\s*{MONEY}\s*|\s*(?:{MONEY}|%)$", r"\1", text, flags=re.IGNORECASE)
    # Many countries write 1.200,50 for 1200.5. A comma before three digits, as in 1,200, still separates thousands.
    if re.fullmatch(r"[+-]?(?:\d+,\d{1,2}|\d{1,3}(?:\.\d{3})+,\d+)", text):
        text = text.replace(".", "").replace(",", ".")
    try:
        value = float(text.replace(",", ""))
    except ValueError:
        return None
    if value != value or abs(value) == float("inf"):
        return None
    return -value if minus else value


def load(path) -> list[dict]:
    try:
        return read_rows(path)
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not saved as UTF-8. In Excel, choose Save As, then 'CSV UTF-8'.") from None


def read_rows(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        heading = f.readline()
        # Excel uses semicolons in many countries, and tabs are common too
        separator = max(",;\t|", key=heading.count)
        f.seek(0)
        rows = [{k: (v or "").strip() for k, v in row.items() if k} for row in csv.DictReader(f, delimiter=separator)]
    if not rows:
        raise ValueError("That file has no rows.")
    return rows


def passes(row: dict, f: Filter) -> bool:
    cell, value = row[f.column], f.value
    if f.test in ("empty", "filled"):
        return bool(cell) == (f.test == "filled")
    if f.test in ("greater", "less", "at_least", "at_most"):
        a, b = number(cell), number(value)
        if b is None:
            a, b = cell or None, value  # compares dates written as 2026-01-31
        if a is None:
            return False
        return {"greater": a > b, "less": a < b, "at_least": a >= b, "at_most": a <= b}[f.test]
    a, b = cell.lower(), value.lower()
    # The same amount can be written in two ways, but a code such as 007 is not the number 7
    if f.test != "contains" and None not in (number(a), number(b)) and not re.match(r"0\d", a) and not re.match(r"0\d", b):
        a, b = number(a), number(b)
    return {"equals": a == b, "not_equals": a != b, "contains": value.lower() in cell.lower()}[f.test]


def shorten(day: str, period: str) -> str:
    """The week, month, quarter or year of a date such as 2026-01-31. Weeks start on Monday, as in ISO 8601."""
    if period == "week":
        try:
            year, week, _ = date.fromisoformat(day[:10]).isocalendar()
        except ValueError:
            return day  # looks like a date, but there is no such day
        return f"{year}-W{week:02}"
    quarter = f"{day[:4]}-Q{(int(day[5:7]) + 2) // 3}"
    return {"month": day[:7], "quarter": quarter, "year": day[:4]}[period]


def run(plan: Plan, rows: list[dict]) -> tuple[list[tuple[str, float]], int]:
    """Carry out the plan. Returns the results and how many cells were skipped for not being numbers."""
    columns = set(rows[0])
    for name in [f.column for f in plan.filters] + [plan.group_by, plan.column]:
        if name is not None and name not in columns:
            raise ValueError(f"There is no column called '{name}'. Columns: {', '.join(rows[0])}")
    if plan.calculate != "count" and plan.column is None:
        raise ValueError("The plan does not say which column to calculate.")
    groups, skipped, names = defaultdict(list), 0, {}
    for row in rows:
        if not all(passes(row, f) for f in plan.filters):
            continue
        key = row[plan.group_by] or "(empty)" if plan.group_by else "all rows"
        if plan.group_by and plan.period != "day" and re.match(r"\d{4}-\d{2}-\d{2}(?!\d)", key):
            key = shorten(key, plan.period)
        key = names.setdefault(" ".join(key.lower().split()), key)  # "Lahore" and "lahore" are one city
        if plan.calculate == "distinct":
            value = " ".join(row[plan.column].lower().split()) or None  # "Lahore" and "lahore " are one city
        else:
            value = 1 if plan.calculate == "count" else number(row[plan.column])
        if value is None:
            skipped += 1
        else:
            groups[key].append(value)
    how = {"count": len, "distinct": lambda values: len(set(values)), "sum": sum, "average": statistics.fmean, "median": statistics.median, "min": min, "max": max}
    results = [(k, how[plan.calculate](v)) for k, v in groups.items()]
    if plan.order != "none":
        results.sort(key=lambda r: r[1], reverse=plan.order == "highest")
    return results[:plan.limit] if plan.limit and plan.limit > 0 else results, skipped


def make_plan(question: str, rows: list[dict]) -> Plan:
    example = lambda column: next((r[column] for r in rows if r[column]), "(empty)")
    examples = "\n".join(f"{c}: {example(c)}" for c in rows[0])
    return ask_json("Turn the question into a plan. Use the column names exactly as written. "
                    "'How many different' is distinct. 'More than 5' is greater, and '5 or more' is at_least. "
                    "For 'by week', 'by month' or 'each year', group by the date column and set period.\n"
                    "Columns, each with an example value:\n" + examples, question, Plan)


def read_plan(path: Path) -> Plan:
    try:
        return Plan.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError:
        raise ValueError(f"{path} was not written by --keep.") from None


def describe(plan: Plan) -> str:
    text = plan.calculate + (f" of {plan.column}" if plan.column else " of rows")
    text += f", for each {plan.group_by}" if plan.group_by else ""
    text += f" (by {plan.period})" if plan.group_by and plan.period != "day" else ""
    text += "".join(f", where {f.column} {f.test.replace('_', ' ')} {f.value}".rstrip() for f in plan.filters)
    return text + (f", {plan.order} first" if plan.order != "none" else "")


def save(path: Path, plan: Plan, results: list[tuple[str, float]]) -> None:
    """Write the results as a new CSV file. Never replaces a file, so the original data is safe."""
    value_title = plan.calculate + (f" of {plan.column}" if plan.column else "")
    # utf-8-sig lets Excel show accented letters correctly
    with path.open("x", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow([plan.group_by or "group", value_title])
        # A spreadsheet would run text that starts like a formula, so a quote mark is put in front
        writer.writerows([f"'{name}" if name[:1] in ("=", "+", "-", "@") else name, value] for name, value in results)


def columns(rows: list[dict]) -> list[str]:
    """One line for each column: how much is filled in, and its range or most common values. Needs no model."""
    lines = []
    for name in rows[0]:
        cells = [row[name] for row in rows if row.get(name)]
        numbers = [n for n in map(number, cells) if n is not None]
        if cells and len(numbers) == len(cells):
            about = f"numbers from {min(numbers):,g} to {max(numbers):,g}"
        else:
            common = Counter(cells).most_common(3)
            about = f"{len(set(cells))} different values, such as " + ", ".join(value for value, _ in common) if cells else "empty"
        lines.append(f"{name}: {len(cells)} of {len(rows)} filled in, {about}")
    return lines


def problems(rows: list[dict]) -> list[str]:
    """Common mistakes that make an answer wrong. Line numbers match the file if no cell contains a line break."""
    found, seen = [], {}
    for line, row in enumerate(rows, 2):
        key = tuple(row.values())
        if key in seen:
            found.append(f"line {line} repeats line {seen[key]}")
        seen.setdefault(key, line)
    for name in rows[0]:
        cells = [(line, row.get(name, "")) for line, row in enumerate(rows, 2)]
        filled = [(line, cell) for line, cell in cells if cell]
        if filled and len(filled) < len(cells):
            found.append(f"{name}: {len(cells) - len(filled)} empty, first on line {next(line for line, cell in cells if not cell)}")
        odd = [(line, cell) for line, cell in filled if number(cell) is None]
        if 0 < len(odd) <= len(filled) * 0.2:  # mostly numbers, so the others are probably mistakes
            found.append(f"{name}: not a number on " + ", ".join(f"line {line} ({cell})" for line, cell in odd[:5]))
        spellings = defaultdict(set)
        for _, cell in filled:
            spellings[" ".join(cell.lower().split())].add(cell)
        found += [f"{name}: written in different ways: {', '.join(sorted(ways))}" for ways in spellings.values() if len(ways) > 1]
    return found


def shares(plan: Plan, results: list[tuple[str, float]]) -> list[str]:
    """Each group as a percentage of all groups shown. Makes sense only for amounts that can be added up."""
    total = sum(value for _, value in results)
    if plan.calculate not in ("count", "sum") or total <= 0 or min(v for _, v in results) < 0:
        raise ValueError("--share works only for counts and sums without negative results.")
    return [f"{name}: {100 * value / total:.1f}%" for name, value in results]


def bars(results: list[tuple[str, float]], width: int = 30) -> list[str]:
    """A small bar chart in plain text. Negative values get no bar, because their size would mislead."""
    longest = max((len(name) for name, _ in results), default=0)
    highest = max((value for _, value in results), default=0)
    return [f"{name:<{longest}}  {'█' * round(width * value / highest) if value > 0 else ''} {value:,.2f}".removesuffix(".00")
            for name, value in results]


def main():
    args = sys.argv[1:]
    chart = "--bars" in args
    share = "--share" in args
    args = [a for a in args if a not in ("--bars", "--share")]
    if len(args) == 2 and args[1] == "--problems":
        print("\n".join(problems(load(Path(args[0])))) or "No problems found.")
        return
    if len(args) == 2 and args[1] == "--columns":
        print("\n".join(columns(load(Path(args[0])))))
        return
    keep = again = None
    if len(args) > 3 and args[-2] == "--keep":
        args, keep = args[:-2], Path(args[-1])
        if keep.exists():
            raise ValueError(f"{keep} already exists. Choose another name.")
    if len(args) in (3, 5) and args[1] == "--again":
        again = read_plan(Path(args.pop(2)))
    if len(args) not in (2, 4) or (len(args) == 4 and args[2] != "--save"):
        sys.exit(__doc__)
    output = Path(args[3]) if len(args) == 4 else None
    if output and output.exists():
        sys.exit(f"{output} already exists. Choose another name.")
    rows = load(Path(args[0]))
    plan = again or make_plan(args[1], rows)
    results, skipped = run(plan, rows)
    print(f"Calculated: {describe(plan)}\n")
    if share and results:
        print("\n".join(shares(plan, results)))
    elif chart and results:
        print("\n".join(bars(results)))
    else:
        for name, value in results or [("no matching rows", 0)]:
            print(f"{name}: {value:,.2f}".removesuffix(".00"))
    if skipped:
        print(f"\n{skipped} cell(s) were skipped because they are {'empty' if plan.calculate == 'distinct' else 'not numbers'}.")
    if keep:
        keep.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
        print(f"\nKept the plan in {keep}")
    if output:
        save(output, plan, results)
        print(f"\nSaved to {output}")


if __name__ == "__main__":
    run_cli(main)
