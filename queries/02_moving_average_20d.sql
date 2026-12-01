-- 20-day moving average of the close and distance of the latest close from it.
-- The window frame "ROWS BETWEEN 19 PRECEDING AND CURRENT ROW" = the current day + the 19 before it.
-- Assets with fewer than 20 observations are excluded (an incomplete average would mislead).
-- Dialect: SQLite. Run: sqlite3 -header -column market_data.db < queries/02_moving_average_20d.sql

WITH moving_averages AS (
    SELECT
        a.symbol,
        p.date,
        p.close,
        AVG(p.close) OVER last_20_days AS ma_20,
        COUNT(*) OVER last_20_days AS observations,
        ROW_NUMBER() OVER (PARTITION BY p.asset_id ORDER BY p.date DESC) AS recency
    FROM daily_prices AS p
    JOIN assets AS a ON a.asset_id = p.asset_id
    WINDOW last_20_days AS (
        PARTITION BY p.asset_id
        ORDER BY p.date
        ROWS BETWEEN 19 PRECEDING AND CURRENT ROW
    )
)
SELECT
    symbol,
    date,
    ROUND(close, 4) AS close,
    ROUND(ma_20, 4) AS ma_20,
    ROUND(100.0 * (close / ma_20 - 1), 2) AS pct_vs_ma_20
FROM moving_averages
WHERE recency = 1
  AND observations = 20
ORDER BY pct_vs_ma_20 DESC;
