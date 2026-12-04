# Automated Market Data Pipeline & Dashboard

![Tests](https://github.com/NacimBouabdallah/market-data-dashboard/actions/workflows/tests.yml/badge.svg)
![Daily update](https://github.com/NacimBouabdallah/market-data-dashboard/actions/workflows/daily-update.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.12-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

A small, end-to-end data pipeline in Python. Every day, it collects price metrics
(open, high, low, close, volume) for a configurable list of 8 assets (US stocks,
index ETFs, crypto and EUR/USD) from the Twelve Data API, enriches the stocks with
company data scraped from Wikipedia with Beautiful Soup, validates everything with
pandas and upserts it into a normalized SQL database. A local Streamlit dashboard
reads only from that database and shows moving averages, daily returns, annualized
volatility, KPI cards and volatility alerts. The pipeline runs daily on GitHub Actions
and is covered by an offline pytest suite.

## Dashboard

![Dashboard screenshot](docs/dashboard.png)

## Architecture

```mermaid
flowchart LR
    API["Twelve Data API<br/>daily OHLCV"] -->|requests + retries| SRC["scraper/sources.py"]
    WIKI["Wikipedia: S#amp;P 500 list<br/>company metadata"] -->|robots.txt check| PARSE["scraper/parsers.py<br/>Beautiful Soup"]
    PARSE --> SRC
    SRC --> CLEAN["scraper/cleaning.py<br/>pandas validation"]
    CLEAN -->|upsert| DB[("SQL database<br/>assets + daily_prices")]
    DB --> DASH["dashboard/<br/>Streamlit + Plotly"]
    DB --> SQL["queries/*.sql<br/>analytical queries"]
    GHA["GitHub Actions<br/>daily, 22:30 UTC"] -.->|python -m scraper.run| SRC
```

## Features

- **One entry point:** `python -m scraper.run` (add `--backfill` to load one year of history)
- **Robust collection:** custom User-Agent, timeouts, exponential-backoff retries on 429/5xx, polite rate limiting, a runtime `robots.txt` check before scraping, logging throughout
- **Isolated HTML parsing:** all Beautiful Soup code lives in `scraper/parsers.py`; columns are matched by header name, with a fallback if the table id changes and a clear `LayoutChangedError` if the page structure breaks
- **Data validation:** type coercion, missing values, impossible OHLC bars, timezone-aware future-date check, de-duplication
- **Idempotent storage:** composite primary key `(asset_id, date)` + `INSERT ... ON CONFLICT DO UPDATE`, so re-running never creates duplicates
- **Portable database layer:** SQLite by default through SQLAlchemy; switching to PostgreSQL is a one-line config change
- **Dashboard:** asset selector, date filter, price with 20/50-day moving averages, daily returns, 20-day annualized volatility, 4 KPI cards, volatility alerts
- **Tested:** 26 offline pytest tests (saved HTML fixture, hand-calculated metrics, temporary SQLite), run in CI on every push

## Data sources

| Data | Source | Access |
|---|---|---|
| Daily OHLCV prices | [Twelve Data](https://twelvedata.com) REST API (free plan) | Official API with a personal key |
| Sector, industry, headquarters of S&P 500 stocks | [Wikipedia: List of S&P 500 companies](https://en.wikipedia.org/wiki/List_of_S%26P_500_companies) | HTML scraping, allowed by `robots.txt` (checked at runtime), content under CC BY-SA |

**Why prices come from an API rather than scraping:** the free quote sites I evaluated
either disallow bots in `robots.txt` or serve a JavaScript bot challenge. Market data is
licensed, so the pipeline uses an official API for prices and keeps HTML scraping for
public reference data where it is permitted. Raw index feeds are paid data, so the
S&P 500 and Nasdaq-100 are tracked through the ETFs that replicate them (SPY, QQQ).

## Quick start

Requires Python 3.12 and a free [Twelve Data](https://twelvedata.com) API key.

**Setup (3 commands, macOS/Linux):**

```bash
git clone https://github.com/NacimBouabdallah/market-data-dashboard.git && cd market-data-dashboard
```

```bash
python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt
```

```bash
cp .env.example .env
```

Then open `.env` and replace `your_key_here` with your API key. On Windows, activate the
environment with `venv\Scripts\activate` and use `copy` instead of `cp`.

**Run:**

```bash
python -m scraper.run --backfill
```

```bash
python -m streamlit run dashboard/app.py
```

The first command loads about one year of history (≈1 minute because of the API rate
limit); the second opens the dashboard at http://localhost:8501.

## Usage

| Task | Command |
|---|---|
| Daily update (last 5 bars per asset) | `python -m scraper.run` |
| One-year backfill | `python -m scraper.run --backfill` |
| Dashboard | `python -m streamlit run dashboard/app.py` |
| Tests | `python -m pytest -v` |
| Example SQL query | `sqlite3 -header -column market_data.db < queries/03_performance_30d.sql` |
| Regenerate `db/schema.sql` | `python -m db.models` |

To track different assets, edit the `assets` list in `config.yaml`; no code change needed.
The exit code is `0` when every asset was updated and `1` otherwise, so schedulers can flag failures.

## Automation

### GitHub Actions (daily)

[`.github/workflows/daily-update.yml`](.github/workflows/daily-update.yml) runs the pipeline
every day at 22:30 UTC (after the US market close) and can be triggered manually. Each run
restores the database saved by the previous run from the Actions cache, updates it, saves it
again and uploads it as a downloadable artifact. If no previous database exists, it runs a
backfill automatically. The API key is stored as the repository secret `TWELVE_DATA_API_KEY`.

> The Actions cache is not permanent storage. For production use, point `database.url` at a
> managed PostgreSQL database.

### cron (macOS / Linux)

Run `crontab -e` and add (every day at 23:30 local time):

```
30 23 * * * cd /path/to/market-data-dashboard && mkdir -p logs && ./venv/bin/python -m scraper.run >> logs/pipeline.log 2>&1
```

### Windows Task Scheduler

In `cmd`:

```
schtasks /Create /TN "MarketDataDaily" /SC DAILY /ST 23:30 /TR "cmd /c cd /d C:\path\to\market-data-dashboard && venv\Scripts\python.exe -m scraper.run >> logs\pipeline.log 2>&1"
```

## Database

The schema is defined once with SQLAlchemy Core in [`db/models.py`](db/models.py);
[`db/schema.sql`](db/schema.sql) is the generated SQL version.

| Table | Contents | Key |
|---|---|---|
| `assets` | symbol, name, asset class, currency, exchange time zone, sector, industry, headquarters | `asset_id` (PK), `symbol` (unique) |
| `daily_prices` | date, open, high, low, close, volume, ingested_at | `(asset_id, date)` (PK), `asset_id` → `assets` (FK) |

- **Upserts:** a re-run updates existing rows instead of duplicating them. A partial intraday bar is overwritten by the final close on the next run.
- **No stored derived values:** % change is computed at read time (SQL `LAG()` or pandas), so it can never disagree with the stored closes.
- **Switching to PostgreSQL:** `pip install "psycopg[binary]"`, then change one line in `config.yaml`:
  `url: postgresql+psycopg://user:password@host:5432/market`. The example queries in `queries/` are written in SQLite dialect.

**Example queries** ([`queries/`](queries)):
1. `01_latest_daily_change.sql`: latest daily % change per asset (`LAG`)
2. `02_moving_average_20d.sql`: 20-day moving average and distance from it (window frame)
3. `03_performance_30d.sql`: best and worst performers over 30 days (`FIRST_VALUE`, `RANK`)

## Metrics explained

Let $P_t$ be the closing price on day $t$.

**Daily return:** the percentage change from one close to the next.

$$r_t = \frac{P_t}{P_{t-1}} - 1$$

**Moving average (n = 20 and 50):** the average of the last $n$ closes. It smooths daily
noise to show the trend. A price above its 50-day MA is commonly read as an uptrend.

$$MA_n(t) = \frac{1}{n} \sum_{i=0}^{n-1} P_{t-i}$$

**Annualized volatility:** the standard deviation of daily returns over a rolling window,
scaled to one year. It measures how much the price typically moves.

$$\sigma_{\text{annual}} = \text{std}(r_{t-19}, \dots, r_t) \times \sqrt{N}$$

$N$ is the number of observations per year: **252** for stocks and ETFs (trading days),
**260** for FX (weekdays) and **365** for crypto (trades every day). Volatility grows with the
square root of time, which is why the scaling uses $\sqrt{N}$.

**KPI cards:** last close, latest daily % change, 30-day annualized volatility, and distance
from the 50-day MA, $\left(\frac{P_t}{MA_{50}(t)} - 1\right) \times 100$.

**Volatility alert:** an asset is flagged when its current 20-day volatility is above **its own**
historical average. Comparing each asset with itself avoids permanently flagging crypto,
which is structurally more volatile than equities.

Indicators are only shown once a full window of data exists (an "MA50" is never computed
from fewer than 50 closes), and they are computed on the full history before the dashboard's
date filter is applied.

## Data quality rules

Applied in [`scraper/cleaning.py`](scraper/cleaning.py) before anything is stored:

1. Numeric and date columns are type-checked; unparseable values become missing and are counted in the logs.
2. Rows without a date, symbol or close are dropped; missing open/high/low/volume are kept as NULL (prices are never invented; FX has no volume).
3. Non-positive prices, negative volume and impossible bars (high below low, close outside the high–low range) are dropped.
4. Bars dated after "today" in the exchange's own time zone are dropped.
5. Duplicates on `(symbol, date)` are removed, and the database primary key enforces uniqueness again.

## Project structure

```
market-data-dashboard/
├── .github/workflows/
│   ├── daily-update.yml     # scheduled pipeline run
│   └── tests.yml            # pytest on every push
├── dashboard/
│   ├── app.py               # Streamlit UI
│   ├── data.py              # read-only database access
│   └── metrics.py           # returns, moving averages, volatility, KPIs, alerts
├── db/
│   ├── models.py            # table definitions (source of truth)
│   ├── schema.sql           # generated DDL
│   └── storage.py           # engine, upserts
├── queries/                 # example analytical SQL
├── scraper/
│   ├── config.py            # config.yaml + .env loading and validation
│   ├── http_client.py       # User-Agent, timeouts, retries, robots.txt
│   ├── parsers.py           # all HTML parsing (Beautiful Soup)
│   ├── sources.py           # API + web page fetching
│   ├── cleaning.py          # pandas validation
│   └── run.py               # entry point
├── tests/                   # pytest suite + saved HTML fixture
├── config.yaml              # assets and settings
├── .env.example             # required environment variables (no secrets)
└── requirements.txt
```

## Testing

```bash
python -m pytest -v
```

All 26 tests run offline: the parser is tested against a saved HTML fixture (including
simulated layout changes), metrics against hand-calculated values, cleaning rules with a
fixed clock, and upserts against a temporary SQLite database.

## Limitations and possible improvements

- **Storage:** the GitHub Actions cache is best-effort; a managed PostgreSQL (one-line switch) would make the scheduled database durable and shareable.
- **Hosting:** deploy the dashboard (e.g. Streamlit Community Cloud) on top of that shared database.
- **Alerting:** send volatility alerts and pipeline failures by email or Slack instead of only showing them on the dashboard.
- **Indicators:** add maximum drawdown, RSI, and range-based volatility estimators (Parkinson, Garman–Klass) that use high/low prices.
- **Data validation:** declare schemas with a library such as pandera and track data-quality metrics over time.
- **Scale:** the free API plan allows 8 requests/minute; tracking many more assets would need batch requests or a paid plan.
- **Engineering:** add linting (ruff) and type checking (mypy) to CI, and a Dockerfile for one-command setup.

## License and data attribution

Code released under the [MIT License](LICENSE). Price data © Twelve Data; company metadata
from Wikipedia under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
This is an educational project, not investment advice.