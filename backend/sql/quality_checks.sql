USE market_intelligence;

-- Overall coverage
SELECT MIN(trade_date) first_date, MAX(trade_date) last_date,
       COUNT(DISTINCT trade_date) trading_dates,
       COUNT(DISTINCT symbol) unique_symbols, COUNT(*) total_bars
FROM daily_ohlcv WHERE series='EQ';

-- Invalid OHLCV invariants
SELECT COUNT(*) invalid_rows
FROM daily_ohlcv
WHERE open<=0 OR high<=0 OR low<=0 OR close<=0 OR volume<0
   OR low>LEAST(open,close) OR high<GREATEST(open,close) OR low>high;

-- Duplicate keys (should return zero rows; primary key also prevents them)
SELECT trade_date,symbol,series,COUNT(*) duplicate_count
FROM daily_ohlcv GROUP BY trade_date,symbol,series HAVING COUNT(*)>1;

-- Monthly coverage
SELECT DATE_FORMAT(trade_date,'%Y-%m') month,
       COUNT(DISTINCT trade_date) trading_days,
       COUNT(DISTINCT symbol) unique_symbols,COUNT(*) total_bars
FROM daily_ohlcv WHERE series='EQ'
GROUP BY DATE_FORMAT(trade_date,'%Y-%m') ORDER BY month;

-- Historical bar/listing mapping coverage
SELECT COUNT(*) total_bars,
       SUM(m.listing_id IS NOT NULL) mapped_bars,
       SUM(m.listing_id IS NULL) unmapped_bars
FROM daily_ohlcv b
LEFT JOIN daily_ohlcv_listing_map m
  ON m.trade_date=b.trade_date AND m.symbol=b.symbol AND m.series=b.series
WHERE b.series='EQ';

-- Effective-dated status/restriction events (no ticker-wide/global flags)
SELECT l.symbol,l.series,l.isin,s.status_code,s.surveillance_framework,
       s.surveillance_stage,s.effective_from,s.effective_to
FROM security_status_history s
JOIN security_listings l ON l.listing_id=s.listing_id
ORDER BY l.symbol,s.effective_from DESC;

-- Benchmark index-history coverage
SELECT i.index_code, i.index_name, COUNT(p.trade_date) sessions,
       MIN(p.trade_date) first_date, MAX(p.trade_date) last_date
FROM market_indices i
LEFT JOIN index_ohlcv p ON p.index_code=i.index_code
GROUP BY i.index_code,i.index_name
ORDER BY i.index_code;

-- Technical indicator run history
SELECT id,started_at,finished_at,start_date,end_date,series,price_basis,
       benchmark_code,status,symbols_processed,rows_read,rows_written,
       benchmark_rows,warning_summary,error_summary
FROM technical_indicator_runs
ORDER BY id DESC LIMIT 10;

-- Indicator coverage and warm-up availability
SELECT COUNT(*) snapshots,
       MIN(trade_date) first_date,MAX(trade_date) last_date,
       COUNT(sma_20) rows_with_sma_20,
       COUNT(sma_50) rows_with_sma_50,
       COUNT(sma_200) rows_with_sma_200,
       COUNT(weekly_sma_30) rows_with_weekly_30w,
       COUNT(high_52w) rows_with_52w_high,
       COUNT(relative_strength_composite) rows_with_rs_composite
FROM technical_indicator_snapshots
WHERE series='EQ';

-- Latest indicator snapshots for a liquid example symbol
SELECT trade_date,symbol,series,close,sma_50,sma_150,sma_200,
       weekly_sma_30,weekly_sma_30_slope_4w_pct,rsi_14,macd_line,
       macd_signal,atr_14,high_52w,low_52w,volume_ratio_20,
       relative_strength_63,relative_strength_126,relative_strength_252,
       relative_strength_composite,rs_percentile,price_basis
FROM technical_indicator_snapshots
WHERE symbol='RELIANCE' AND series='EQ'
ORDER BY trade_date DESC LIMIT 5;
