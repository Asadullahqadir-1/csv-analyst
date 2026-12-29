# CSV Analyst

Ask a spreadsheet questions in plain English. The AI plans the steps and code does the maths.

Runs on your own computer with a free local model. No API key, no paid service.

## Set up

Install [Ollama](https://ollama.com) and Python 3.11 or newer, then:

```
ollama create local-ai -f Modelfile
pip install -r requirements.txt
```

If your computer is slow, set the environment variable `OLLAMA_TIMEOUT` to the number of seconds to wait
for a reply. Without it, that is 300.

## Use it

```
python analyst.py example/sales.csv "Total amount by city, highest first" --bars
python analyst.py sales.csv --columns
python analyst.py sales.csv --problems
python analyst.py sales.csv "Average amount by city, highest first"
```

Add `--bars` to see the result as a small bar chart. The right answer for the example is:

```
Lahore     ██████████████████████████████ 52,630
Karachi    ██████████████████████████ 45,470
Multan     █████████████████████ 35,980
Islamabad  ███████████████████ 33,490
```

Add `--share` to see each group as a percentage of the groups shown.

Add `--save result.csv` to keep the result as a new CSV file. It never replaces an existing file.

Questions such as "total amount by month", or by week, quarter or year, work when dates are written like `2026-01-31`.

For a report you make every month, keep the plan and run it on each new file. The second command needs
no model and always calculates the same thing:

```
python analyst.py january.csv "Total amount by city" --keep plan.json
python analyst.py february.csv --again plan.json
```

## How it works

1. The model sees column names with one example value each, not the whole file.
2. It returns a plan: filters, grouping, calculation and order.
3. Code checks the plan and does the maths, so the model never does arithmetic.
4. The plan is shown with the answer, so you can see what was calculated.

## Limits

- One calculation per question. It cannot join files or draw charts.
- Dates compare correctly only when written like `2026-01-31`.
- The automated tests (`pytest`) use a stand-in for the model. Answer quality with a real model
  has not been measured.
