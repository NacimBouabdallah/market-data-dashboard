-- Best and worst performers over the last 30 calendar days.
-- Return = latest close / first close inside the window - 1.
-- Dialect: SQLite (DATE(x, '-30 days'); in PostgreSQL: MAX(date) - INTERVAL '30 days').
-- Run: sqlite3 -header -column market_data.db < queries/03_performance_30d.sql

WITH window_start AS (
    SELECT DATE(MAX(date), '-30 days') AS start_date
    FROM daily_prices
),
window_prices AS (
    SELECT
        p.asset_id,
        p.date,
        p.close,
        FIRST_VALUE(p.close) OVER (PARTITION BY p.asset_id ORDER BY p.date) AS first_close,
        ROW_NUMBER() OVER (PARTITION BY p.asset_id ORDER BY p.date DESC) AS recency
    FROM daily_prices AS p
    CROSS JOIN window_start AS w
    WHERE p.date >= w.start_date
)
SELECT
    RANK() OVER (ORDER BY wp.close / wp.first_close DESC) AS performance_rank,
    a.symbol,
    a.asset_class,
    ROUND(100.0 * (wp.close / wp.first_close - 1), 2) AS return_30d_pct
FROM window_prices AS wp
JOIN assets AS a ON a.asset_id = wp.asset_id
WHERE wp.recency = 1
ORDER BY performance_rank;