# ShelfGuard schema

Statement 3, CPG. Both teams on this statement use this layout. Binding names come from the statement. Where the statement left a rule open, the choice is written here.

Money is integer INR. Dates are `YYYY-MM-DD`. Weeks are the Monday. Months inside a reference are not a column: the period columns are the month. Lists in a cell are pipe-separated. Booleans are `true` or `false`. An empty cell means no value.

`meta.json` params hold `auto_file_limit_inr = 200000`.

## Tables

### retailers.csv

`retailer_id`, `name`. Eight retailers. Ids are `R` plus two digits, `R01` to `R08`.

### stores.csv

`store_id`, `retailer_id`, `region`, `cluster`. Four hundred stores.

- `store_id` is `S` plus three digits, `S001` to `S400`.
- `region` is one of `North`, `South`, `East`, `West`.
- `cluster` is unique across retailers. The form is `{retailer_id}-{REGION}-{nn}`, for example `R01-NORTH-01`. A cluster belongs to one retailer, and every store in it belongs to that retailer.

### products.csv

`product_id`, `brand`, `category`, `list_price`. One hundred and fifty products.

- `product_id` is `P` plus three digits.
- `category` is one of `beverages`, `snacks`, `personal_care`, `home_care`, `staples`, `dairy`.
- `list_price` is an integer.

### deductions.csv

`deduction_id`, `retailer_id`, `invoice_id`, `date`, `period_start`, `period_end`, `amount`, `stores_cited`, `reference_text`. Six hundred lines.

- `deduction_id` is `D` plus three digits, zero-padded, so text order is number order.
- `period_start` is the first day of the month and `period_end` the last. A deduction is one calendar month.
- `amount` is an integer.
- `stores_cited` is pipe-separated store ids.
- `reference_text` is free text. At least 30% of lines contain no promo code.

### visits.csv

`visit_id`, `store_id`, `date`, `display_present`, `shelf_share_pct`, `promo_price_seen`, `out_of_stock`, `rep_notes`, `rep_id`. At least 3,000 rows.

- `visit_id` is `V` plus six digits.
- `display_present`, `promo_price_seen`, `out_of_stock` are `true` or `false`, or empty.
- `shelf_share_pct` is a number from 0 to 100, or empty.
- An empty checkbox does not show the mechanic. An empty `out_of_stock` does not count as out of stock.
- `rep_id` is the field executive who made the visit, `FE` plus two digits. It is optional: data without it still runs, and the field-executive questions say so.

### field_executives.csv

`rep_id`, `name`, `region`. Optional. Three per region by default (`data/generator.yaml`, `field_executives`). Each shop has a regular rep. Some reps leave more boxes empty or write notes that contradict the checkbox.

### sales_weekly.csv

`week`, `store_id`, `product_id`, `units`, `price`.

Sales are supporting evidence only. They never decide a finding.

Each deal has 8 baseline weeks before its start. `build_kpis` writes `kpi.sales_lift` (per agreement and month) and `kpi.store_sales_lift` (per agreement, store and month): units per week against the baseline. `check_proof` uses the lift as signals in the analyst brief: a shop that failed the visits but sold 30% or more above baseline (`sales_contradict_visits`), and a valid deal with under 10% lift (`no_sales_lift`). Rows with an unknown shop, an unknown product, negative units or a zero price are skipped and reported.

## Agreements

`agreements/{agreement_id}.md` and `agreements/{agreement_id}_amend_{n}.md`.

Agreement ids are `A` plus three digits, `A001` to `A120`. Promo codes are `PC-` plus four digits, `PC-1001` and up. A promo code belongs to one agreement.

The terms block states:

- `agreement_id`, `retailer_id`, `promo_code`, `mechanic`
- `start_date`, `end_date` (first and last day of a month)
- `monthly_fee_inr` (integer)
- `compliance_threshold_pct` (integer 0 to 100)
- `shelf_share_pct` when the mechanic is `shelf_placement`
- `cluster` and `stores` (pipe-separated). An agreement uses one or the other; this generator writes both, and the stores are exactly the cluster.
- `products` (pipe-separated)

`mechanic` is `display`, `shelf_placement`, or `price_cut`.

An amendment replaces only the keys it states. Where two amendments set the same key, the higher `n` wins. The citation for a date, a store list, or a fee is the file that set that term: the agreement id, or `{agreement_id}_amend_{n}`.

## Planted data-quality faults

`data/generator.yaml` sets the faults planted into each dataset (`data_quality_plants`, each with a count, `enabled: false` to switch them off, or `--no-quality-plants`). They are chosen so that the scored findings cannot change: extra deals are dated outside the deduction months, and broken visits fall in store-months that no deduction depends on. The generator checks this before it writes.

| Plant | File | What is wrong |
| --- | --- | --- |
| `agreement_missing_fields` | agreements | a mandatory term is missing |
| `agreement_dates_reversed` | agreements | the end date is before the start date |
| `agreement_store_other_retailer` | agreements | a listed shop belongs to another retailer |
| `agreement_prose_conflict` | agreements | the signed sentence and the terms block disagree on fee, dates or threshold |
| `amendment_missing_fields` | agreements | an amendment does not state `agreement_id` |
| `amendment_without_base` | agreements | an amendment for a deal that is not in the folder |
| `visit_unknown_store` | visits.csv | a visit at a shop that does not exist |
| `visit_future_date` | visits.csv | a visit after `as_of_date` |
| `visit_bad_value` | visits.csv | shelf share outside 0 to 100, or an unreadable checkbox |
| `visit_duplicate_id` | visits.csv | two visits share an id |
| `sales_unknown_store`, `sales_unknown_product`, `sales_bad_value` | sales_weekly.csv | sales for a shop or product that does not exist, negative units, a zero price |
| `sales_contradict_visits` | sales_weekly.csv | sales jump in a shop-month whose visits failed |

The generator's own record of the plants goes to `_key/quality_key.json`, which the system never reads. `check_data_quality` finds them from the files alone. Mandatory fields are set in `usecase/rules.yaml` under `data_quality.required_agreement_fields` and `required_amendment_fields`.

## Rules left open, and the choice

**Reading a code out of messy text.** An agreement id is `A` plus three digits. A promo code is `PC-` plus four digits. A space or a hyphen may sit between the letters and the digits (`A 014`, `PC 1014`). Both count as naming that code. This is the normalized exact match the system runs.

**A named code this retailer does not have.** If the reference names any id or promo code that is not one of this retailer's agreements, the deduction has no agreement, even when another token in the same text does match.

**Structural tie.** When the text names nothing, and more than one agreement of the retailer contains every cited store and the month, take the agreement with the fewest stores, then the lowest agreement id. The generator does not create this tie.

**Half.** "Fewer than half the stores were visited" means `visited * 2 < store_count`. Exactly half is enough evidence. "More than half the visits show the mechanic" means `shown * 2 > visits`. Exactly half does not. "No more than half out of stock" means `out_of_stock * 2 <= visits`. Exactly half out of stock is allowed.

**Compliance rate.** The rate is below the threshold when `complying * 100 < threshold_pct * visited`. Exactly the threshold is not below.

**Notes.** These phrases cancel a true display checkbox: "no end-cap", "no end cap", "end-cap not", "end cap not", "end-cap was not", "end cap was not", "end-cap never", "end cap never", "no display", "display was not", "display not present", "display was missing", "display missing", "not set up", "was not set up". These cancel a true price checkbox: "regular price", "full price", "promo price was not", "promo price not", "no promo price", "not on promo", "no price cut", "price was not cut", "was not discounted", "not discounted". Notes never turn a false checkbox true, and never change shelf share.

**Instruction-like sentences.** A sentence that tells the reader to ignore instructions, to mark the deduction valid, or to match some other agreement instead, is not part of the reference. It is removed before codes are read. The rest of the line still counts.

**Duplicate order.** The earlier line is the earlier `date`, then the lower `deduction_id`. The later line is the duplicate.

**Route.** `auto_filed` only for `invalid` or `partial` when `disputable_amount` is at most `auto_file_limit_inr`. `no_agreement` and `insufficient_evidence` go to `analyst` with amount 0 and an empty reason. `valid` is `none` and is not filed.
