# Bet Summary Report Generator

Generates a per-market summary report (total bets, total stake, total payout,
margin, and win rate) from a day's bet records.

This started as a quick internal script and has been refactored for
production use — see the comment block at the top of `bet_summary.py` for a
rundown of what changed and why.

## What it does

Given a CSV of individual bets, the script groups them by market and
calculates:

| Field           | Meaning                                                |
|------------------|--------------------------------------------------------|
| `total_bets`     | Number of bets placed on that market                   |
| `total_stake`    | Sum of all stakes placed                                |
| `total_payout`   | Sum of payouts on winning bets (`payout > 0`)           |
| `margin`         | House margin, as a % of total stake                    |
| `win_rate`       | % of bets where `payout > 0`                            |

The result is written out as a JSON report.

## Input format

The script expects a CSV with at least these columns:

```
market,stake,payout
Football,10,0
Football,20,36
...
```

A sample file (`bets.csv`) is included in this repo for testing.

## Requirements

- Python 3.9+
- pandas

```bash
pip install pandas
```

## Usage

Run with the defaults (reads `bets.csv`, writes `report.json` in the current
directory):

```bash
python bet_summary.py
```

Or point it at specific files:

```bash
python bet_summary.py path/to/bets.csv -o path/to/report.json
```

### Example output

Running it against the included `bets.csv` produces:

```json
{
  "Football": {
    "total_bets": 6,
    "total_stake": 83,
    "total_payout": 95,
    "margin": -14.46,
    "win_rate": 50.0
  },
  "Horse Racing": {
    "total_bets": 5,
    "total_stake": 125,
    "total_payout": 80,
    "margin": 36.0,
    "win_rate": 40.0
  },
  "Tennis": {
    "total_bets": 4,
    "total_stake": 60,
    "total_payout": 50,
    "margin": 16.67,
    "win_rate": 50.0
  }
}
```

## Notes on the refactor

The original script worked but had a few issues that would've caused
problems in production:

- **Performance**: it looped over every row with `iterrows()`, which doesn't
  scale well past a small test file. The refactor uses a vectorized
  `groupby().agg()` instead.
- **Hardcoded paths**: the input/output filenames were baked into the
  script. They're now CLI arguments (with the original filenames kept as
  defaults, so existing usage still works).
- **No error handling**: a missing file or malformed CSV would crash with a
  raw pandas traceback. The script now validates the input and fails with a
  clear error message and a non-zero exit code.
- **No logging**: replaced the lone `print('done')` with proper logging, so
  this plays nicer if it's ever run as part of a larger pipeline.
- **New field**: added `win_rate`, the percentage of bets per market where
  `payout > 0`.

## Project structure

```
.
├── bet_summary.py   # main script
├── bets.csv         # sample input data
├── report.json      # generated output (after running the script)
└── README.md
```
