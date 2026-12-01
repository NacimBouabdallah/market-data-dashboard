-- Generated from db/models.py by `python -m db.models`. Do not edit by hand.

CREATE TABLE assets (
	asset_id INTEGER NOT NULL, 
	symbol VARCHAR(20) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	asset_class VARCHAR(10) NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	exchange_timezone VARCHAR(50), 
	sector VARCHAR(100), 
	industry VARCHAR(200), 
	headquarters VARCHAR(200), 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (asset_id), 
	CONSTRAINT ck_assets_asset_class CHECK (asset_class IN ('stock', 'etf', 'crypto', 'fx')), 
	UNIQUE (symbol)
);

CREATE TABLE daily_prices (
	asset_id INTEGER NOT NULL, 
	date DATE NOT NULL, 
	open FLOAT, 
	high FLOAT, 
	low FLOAT, 
	close FLOAT NOT NULL, 
	volume FLOAT, 
	ingested_at DATETIME NOT NULL, 
	PRIMARY KEY (asset_id, date), 
	CONSTRAINT ck_daily_prices_close_positive CHECK (close > 0), 
	FOREIGN KEY(asset_id) REFERENCES assets (asset_id)
);

CREATE INDEX ix_daily_prices_date ON daily_prices (date);
