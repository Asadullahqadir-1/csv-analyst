import csv
import sys

import pytest

import analyst
from analyst import Filter, Plan, load, make_plan, number, run

CSV = "\ufeffcity,amount,day\nLahore,\"1,000\",2026-01-05\nKarachi,500,2026-01-20\nLahore,2000,2026-02-01\nKarachi,n/a,2026-02-03\n"


@pytest.fixture
def rows(tmp_path):
    (tmp_path / "s.csv").write_text(CSV, encoding="utf-8")
    return load(tmp_path / "s.csv")


def test_group_average_and_skipped_cells(rows):
    assert run(Plan(calculate="average", column="amount", group_by="city", order="highest"), rows) == (
        [("Lahore", 1500), ("Karachi", 500)], 1)


def test_filters_on_text_numbers_and_dates(rows):
    count = lambda *f: dict(run(Plan(calculate="count", filters=[Filter(column=c, test=t, value=v) for c, t, v in f]), rows)[0])
    assert count(("city", "equals", "lahore")) == {"all rows": 2}
    assert count(("amount", "greater", "900")) == {"all rows": 2}
    assert count(("day", "greater", "2026-01-31"), ("city", "contains", "kar")) == {"all rows": 1}
    assert count(("city", "equals", "Quetta")) == {}


def test_invented_column_is_refused(rows):
    with pytest.raises(ValueError, match="profit"):
        run(Plan(calculate="sum", column="profit"), rows)
    with pytest.raises(ValueError):
        run(Plan(calculate="sum"), rows)


def test_model_sees_columns_with_examples(rows, monkeypatch):
    seen = []
    monkeypatch.setattr(analyst, "ask_json", lambda system, *a: seen.append(system) or Plan(calculate="count"))
    make_plan("How many?", rows)
    assert "city: Lahore" in seen[0] and "Karachi" not in seen[0]


def test_result_can_be_saved_but_never_replaces_a_file(tmp_path, monkeypatch, capsys):
    data, output = tmp_path / "data.csv", tmp_path / "result.csv"
    data.write_text("city,amount\nLahore,10\n\"Köln, West\",30\n", encoding="utf-8")
    plan = Plan(filters=[], group_by="city", calculate="sum", column="amount", order="highest", limit=None)
    monkeypatch.setattr(analyst, "ask_json", lambda *a, **k: plan)
    monkeypatch.setattr(sys, "argv", ["analyst.py", str(data), "Total by city", "--save", str(output)])
    analyst.main()
    with output.open(encoding="utf-8-sig", newline="") as file:
        assert list(csv.reader(file)) == [["city", "sum of amount"], ["Köln, West", "30.0"], ["Lahore", "10.0"]]

    before = data.read_text(encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["analyst.py", str(data), "Total by city", "--save", str(data)])
    with pytest.raises(SystemExit, match="already exists"):
        analyst.main()
    assert data.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("text, value", [
    ("1,200", 1200), ("$1,200.50", 1200.5), ("Rs. 500", 500), ("Rs 500", 500), ("500 PKR", 500), ("-$5", -5), ("€ -5", -5),
    ("25%", 25), ("(300)", -300), ("($300)", -300), ("1e3", 1000),
    ("", None), ("n/a", None), ("nan", None), ("inf", None), ("Rs", None), ("12 boxes", None), ("2026-01-05", None)])
def test_reads_numbers_the_way_people_write_them(text, value):
    assert number(text) == value


@pytest.mark.parametrize("text", ["city;amount\nLahore;1,000\n", "city\tamount\nLahore\t1,000\n", "\ufeffcity,amount\nLahore,\"1,000\"\n"])
def test_other_separators_work(tmp_path, text):
    (tmp_path / "s.csv").write_text(text, encoding="utf-8")
    assert load(tmp_path / "s.csv") == [{"city": "Lahore", "amount": "1,000"}]


def test_an_older_file_format_gets_clear_advice(tmp_path):
    (tmp_path / "s.csv").write_bytes("city,amount\nK\u00f6ln,5\n".encode("cp1252"))
    with pytest.raises(ValueError, match="CSV UTF-8"):
        load(tmp_path / "s.csv")


def test_at_least_and_at_most_include_the_number_itself(rows):
    def days(test, value):
        plan = Plan(calculate="count", filters=[Filter(column="amount", test=test, value=value)])
        return sum(count for _, count in run(plan, rows)[0])
    assert (days("greater", "1000"), days("at_least", "1000")) == (1, 2)
    assert (days("less", "1000"), days("at_most", "1000")) == (1, 2)


def test_dates_can_be_grouped_by_month_or_year(rows):
    plan = Plan(calculate="sum", column="amount", group_by="day", period="month")
    assert run(plan, rows)[0] == [("2026-01", 1500), ("2026-02", 2000)]
    assert run(plan.model_copy(update={"period": "year"}), rows)[0] == [("2026", 3500)]
    assert "for each day (by month)" in analyst.describe(plan)
    by_city = Plan(calculate="count", group_by="city", period="year")
    assert dict(run(by_city, rows)[0]) == {"Lahore": 2, "Karachi": 2}  # not a date, so left as it is


def test_columns_are_described_without_the_model(tmp_path, monkeypatch, capsys):
    (tmp_path / "s.csv").write_text('city,amount,note\nLahore,"1,000",\nLahore,5,\nKarachi,,\n', encoding="utf-8")
    monkeypatch.setattr(analyst, "ask_json", lambda *a, **k: pytest.fail("the model should not be called"))
    monkeypatch.setattr(sys, "argv", ["analyst.py", str(tmp_path / "s.csv"), "--columns"])
    analyst.main()
    assert capsys.readouterr().out.splitlines() == [
        "city: 3 of 3 filled in, 2 different values, such as Lahore, Karachi",
        "amount: 2 of 3 filled in, numbers from 5 to 1,000", "note: 0 of 3 filled in, empty"]


def test_bars_are_in_proportion():
    assert analyst.bars([("Lahore", 200), ("Swat", 100.5), ("Loss", -5)], width=4) == [
        "Lahore  ████ 200", "Swat    ██ 100.50", "Loss     -5"]
    assert analyst.bars([("a", 0)]) == ["a   0"] and analyst.bars([]) == []


def test_the_example_gives_the_answer_shown_in_the_readme():
    rows = load(analyst.Path(analyst.__file__).with_name("example") / "sales.csv")
    assert run(Plan(calculate="sum", column="amount", group_by="city", order="highest"), rows)[0] == [('Lahore', 52630.0), ('Karachi', 45470.0), ('Multan', 35980.0), ('Islamabad', 33490.0)]


def test_problems_in_the_data_are_listed():
    amounts = ["5", "6", "7", "8", "n/a"]
    rows = [{"city": "Lahore", "amount": a} for a in amounts] + [{"city": "LAHORE", "amount": ""}, {"city": "Lahore", "amount": "5"}]
    assert analyst.problems(rows) == ["line 8 repeats line 2", "city: written in different ways: LAHORE, Lahore",
                                      "amount: 1 empty, first on line 7", "amount: not a number on line 6 (n/a)"]
    assert analyst.problems([{"a": "x"}, {"a": "y"}]) == []


def test_different_values_are_counted(rows):
    assert run(Plan(calculate="distinct", column="city"), rows) == ([("all rows", 2)], 0)
    mixed = [{"city": c} for c in ("Lahore", "lahore ", "", "Karachi")]
    assert run(Plan(calculate="distinct", column="city"), mixed) == ([("all rows", 2)], 1)


def test_the_reason_for_skipping_is_right(tmp_path, monkeypatch, capsys):
    (tmp_path / "s.csv").write_text("city,n\nLahore,1\n,2\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["analyst.py", str(tmp_path / "s.csv"), "how many cities"])
    for how, reason in (("distinct", "are empty"), ("sum", "not numbers")):
        monkeypatch.setattr(analyst, "make_plan", lambda *a: Plan(calculate=how, column="city"))
        analyst.main()
        assert f"skipped because they {reason}" in capsys.readouterr().out.replace("are not", "not")


def test_dates_are_grouped_by_quarter():
    data = [{"day": d, "n": "1"} for d in ("2026-01-31", "2026-03-31", "2026-04-01", "2026-12-31", "soon")]
    assert run(Plan(calculate="count", group_by="day", period="quarter"), data)[0] == [
        ("2026-Q1", 2), ("2026-Q2", 1), ("2026-Q4", 1), ("soon", 1)]


def test_empty_and_filled_cells():
    data = [{"phone": p} for p in ("0300", "", "0301")]
    plan = lambda test: Plan(calculate="count", filters=[Filter(column="phone", test=test)])
    assert run(plan("empty"), data)[0] == [("all rows", 1)] and run(plan("filled"), data)[0] == [("all rows", 2)]
    assert analyst.describe(plan("empty")) == "count of rows, where phone empty"


def test_share_of_the_total():
    plan = Plan(calculate="sum", column="n", group_by="c")
    assert analyst.shares(plan, [("a", 30.0), ("b", 10.0)]) == ["a: 75.0%", "b: 25.0%"]
    for wrong, results in ((Plan(calculate="average", column="n"), [("a", 1.0)]), (plan, [("a", 5.0), ("b", -1.0)]), (plan, [("a", 0.0)])):
        with pytest.raises(ValueError, match="only for counts and sums"):
            analyst.shares(wrong, results)


def test_a_kept_plan_runs_again_without_the_model(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "jan.csv").write_text("city,n\nLahore,1\n", encoding="utf-8")
    (tmp_path / "feb.csv").write_text("city,n\nLahore,7\nMultan,2\n", encoding="utf-8")
    monkeypatch.setattr(analyst, "make_plan", lambda *a: Plan(calculate="sum", column="n", group_by="city"))
    monkeypatch.setattr(sys, "argv", ["analyst.py", "jan.csv", "total by city", "--keep", "plan.json"])
    analyst.main()
    monkeypatch.setattr(analyst, "make_plan", lambda *a: pytest.fail("the model should not be called"))
    monkeypatch.setattr(sys, "argv", ["analyst.py", "feb.csv", "--again", "plan.json", "--save", "out.csv"])
    analyst.main()
    assert "Lahore: 7\nMultan: 2" in capsys.readouterr().out and (tmp_path / "out.csv").exists()
    (tmp_path / "plan.json").write_text("{}")
    with pytest.raises(ValueError, match="not written by --keep"):
        analyst.read_plan(tmp_path / "plan.json")


def test_decimal_commas():
    assert [number(t) for t in ("12,50", "1.200,50", "-3,5", "€ 9,99")] == [12.5, 1200.5, -3.5, 9.99]
    assert [number(t) for t in ("1,200", "1,00,000", "1,200.50")] == [1200, 100000, 1200.5]


def test_formulas_are_disarmed_when_saving(tmp_path):
    analyst.save(tmp_path / "o.csv", Plan(calculate="count", group_by="c"), [("=1+1", 2), ("Lahore", 3)])
    assert (tmp_path / "o.csv").read_text(encoding="utf-8-sig").splitlines()[1:] == ["'=1+1,2", "Lahore,3"]


def test_equal_numbers_may_be_written_differently():
    same = lambda cell, value, test="equals": analyst.passes({"x": cell}, Filter(column="x", test=test, value=value))
    assert same("1,200.00", "1200") and same("Rs 500", "500") and not same("1,200", "1200", "not_equals")
    assert not same("007", "7") and not same("", "0")


def test_spelling_with_other_capitals_is_the_same_group():
    rows = [{"city": "Lahore"}, {"city": "lahore"}, {"city": "LAHORE"}, {"city": "Multan"}]
    assert run(Plan(calculate="count", group_by="city"), rows)[0] == [("Lahore", 3), ("Multan", 1)]


def test_weeks():
    days = [{"day": d} for d in ("2026-01-05", "2026-01-11", "2026-01-12", "2027-01-01", "2026-02-31")]
    assert run(Plan(calculate="count", group_by="day", period="week"), days)[0] == [
        ("2026-W02", 2), ("2026-W03", 1), ("2026-W53", 1), ("2026-02-31", 1)]
