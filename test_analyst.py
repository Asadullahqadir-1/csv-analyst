import pytest

import analyst
from analyst import Filter, Plan, load, make_plan, run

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
