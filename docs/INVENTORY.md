# Materials inventory and supplier price outlook

The office uses **Stock** (`/#/inventory`) to add materials, set reorder points, receive stock, issue it to jobs, log job returns, and record physical counts. Quantities use the SKU's fixed unit; correct unit setup before recording movements. One balance per SKU is intentional in this first release; the storage label is informational, not multi-warehouse stock tracking. The screen requires a signed-in administrator and is not available to the public demo or crew. It does not change the job receipt ledger, accounting, or existing estimate prices.

## Try on an isolated copy

Follow the README scratch-instance instructions with a new SQLite file, demo users enabled and automatic demo login off. Sign in as the locally seeded administrator, open Stock, then:

1. Add a sample material such as PLY-34 with stock unit “sheet,” reorder point 5 and location “Shop rack A.”
2. Receive 12 sheets. Create a synthetic job in Jobs, then issue 8 sheets to it. The dashboard should show 4 on hand and a reorder flag. Return 2 to get 6. Open the movement history to see timestamps, the job, and operator.
3. Enter six or more synthetic dated quotes spanning four weeks, all for the same supplier and product specification. Check the 14-, 30- and 60-day outlooks and compare against recent observations. Different suppliers are shown separately.

## How the numbers work

- Balances are stored as integer thousandths; transaction retries do not add a second movement. Counts use the displayed balance as a concurrency guard. Issues cannot take stock below zero and job returns cannot exceed that job's outstanding issues. No movement deletes. Use a dated count with a reason to reconcile physical stock.
- Stock coverage is a simple 30-day net issue pace. It only appears with a positive net quantity and issues on at least two dates. Reorder flags are based on the configured reorder point, not a purchase recommendation.
- The quote outlook uses at most 24 observations from the last year, for one supplier and one unit. It shows no estimate with fewer than six quotes over 28 days, fewer than three qualifying backtests, or a latest quote older than 45 days. The last price is the baseline. A fitted trend is used only when it improves walk-forward mean absolute error by more than 20%, has eight or more quotes, and is not extended beyond twice the median tested gap. Quotes use the total divided by the number of stock units: $48 for four pieces becomes $12 each. Compare like-for-like supplier locations and price tiers; pack conversion does not remove volume discounts. Historical mean absolute error is measured over actual quote gaps, whose median is shown; it is not a validated 14-, 30-, or 60-day error or confidence interval. No broker, vendor, commodity feed, automatic buy, or purchase order is connected. Log pricing consistently in USD excluding tax and freight.

The release adds three SQLite tables. No live inventory is seeded. Before using real material data, check backups and role access on the private deployment, have Anthony verify units and opening counts, and confirm which supplier quotes can be used. Browser QA uses synthetic data and desktop/phone-size emulation, not a field device.
