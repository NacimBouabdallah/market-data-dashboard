-- Latest daily % change per asset, computed from consecutive closes with LAG().
-- % change is derived at read time (not stored) so it always matches the stored closes.
-- Dialect: SQLite. Run: sqlite3 -header -column market_data.db < queries/01_latest_daily_change.sql

WITH changes AS (
    SELECT
        a.symbol,
        a.asset_class,
        p.date,
        p.close,
        LAG(p.close) OVER (PARTITION BY p.asset_id ORDER BY p.date) AS previous_close,
        ROW_NUMBER() OVER (PARTITION BY p.asset_id ORDER BY p.date DESC) AS recency
    FROM daily_prices AS p
    JOIN assets AS a ON a.asset_id = p.asset_id
)
SELECT
    symbol,
    asset_class,
    date,
    ROUND(close, 4) AS close,
    ROUND(100.0 * (close - previous_close) / previous_close, 2) AS change_pct
FROM changes
WHERE recency = 1
ORDER BY change_pct DESC;