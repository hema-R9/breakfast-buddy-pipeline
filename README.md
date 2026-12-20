# Breakfast Buddy: data pipeline

Breakfast Buddy is a Flutter and Firebase ordering app. This repo is the analytics side of it: pull the Firestore collections out, clean them into flat tables, and build a Power BI dashboard on top.

Three stages:

1. `export.py` turns the Firestore collections into `raw/*.json`.
2. `clean_all.py` turns `raw/*.json` into `clean/*.csv` plus a set of `analysis/*.csv` summaries.
3. `Breakfast_Buddy_dashboard.pbix` is the Power BI report built on the `clean/` tables.

## Files

| File | Role |
| --- | --- |
| `export.py` | Firestore to JSON export |
| `clean_all.py` | Cleaning and analysis script |
| `requirements.txt` | Python dependencies |
| `Breakfast_Buddy_dashboard.pbix` | Power BI report |

## Running the pipeline

### Install

```bash
pip install -r requirements.txt
```

### 1. Export from Firestore

`export.py` reads the collections `orders`, `products` and `categories` and writes one JSON file per collection.

- In the Firebase console go to Project settings, Service accounts, Generate new private key, and save the file next to `export.py` as `key.json`. It is in `.gitignore`; never commit it.
- Run `python export.py`. It writes `orders.json`, `products.json` and `categories.json` into the current directory.
- Move those three files into `bb/raw/`.

### 2. Clean

The script expects this layout:

```
bb/
  raw/orders.json  raw/products.json  raw/categories.json
  clean_all.py
  clean/      (created by the script)
  analysis/   (created by the script)
```

Run it from inside `bb/`:

```bash
python clean_all.py
```

The script changes into its own folder first, so the working directory does not matter. It writes:

- `clean/orders.csv`, `clean/order_items.csv`, `clean/products.csv`, `clean/categories.csv`
- `clean/cleaning_log.csv`, the row count at every step
- `analysis/kpi.csv`, `analysis/top_products.csv`, `analysis/sales_by_category.csv`, `analysis/peak_hours.csv`, `analysis/daily_trend.csv`

Console output is in English on purpose: the Windows console raises `UnicodeEncodeError` when Python prints Arabic.

### 3. Open the dashboard

Open `Breakfast_Buddy_dashboard.pbix` in Power BI Desktop, then go to Transform data, Data source settings and point the CSV queries at your own `clean/` folder. The report uses a custom theme and has cards for total revenue, order count, average order value and best seller, charts for top products by revenue, revenue by category, orders by hour of day and daily revenue trend, and a category slicer.

## What the cleaning does

- **Dates.** `createdAt` arrives in two shapes: a Firestore timestamp object with `_seconds`, or an ISO string. Both are parsed to UTC and converted to Africa/Cairo, and `date` and `hour` come from the Cairo time.
- **Drops.** Cancelled orders (status `cancelled` or `canceled`, both spellings occur), orders with no readable date, and orders with no readable total. Every count lands in `cleaning_log.csv`.
- **Line items.** `orders[].items` is exploded into `order_items`; `totalPrice` is recomputed as `price * quantity` where it is missing.
- **Joins.** `order_items` picks up product and category names, and products with no matching category fall back to `Uncategorized`.
- **Summaries.** KPIs, revenue by product, revenue by category, orders by hour, and daily orders and revenue.

## Data-quality findings

Seven problems in the app's data, and how the script handles each one.

1. **Demo orders are mixed in with real orders.** Some carry an `isDemo` flag, some only give themselves away by an id starting with `demo_order` or the customer name "Demo Customer". The script flags each order with `is_demo`, `data_source` and `demo_evidence` instead of deleting it, so the dashboard can filter demo out with one click.
2. **Two categories own zero products.** They stay in `raw/categories.json` but are dropped from `categories.csv`, and every category now carries `productCount` and `has_products`.
3. **Duplicate products.** Pancakes and Pancakes with Honey are both 70; Croissant is 65 and Butter Croissant is 35. The script adds `duplicate_group`, `canonicalProductId` and `productName_canonical`, and flags the price conflict, but it never merges rows: merging is a business decision, not a cleaning step.
4. **Test products in the catalogue.** Products named `ppp`, `uuyyy`, `oooooo` and anything priced at zero or below are flagged `is_test_product`.
5. **Revenue needs a status split.** Cancelled orders are gone, but orders that are pending, preparing, on the way or ready are money taken and work not finished. Each order gets `status_group`, `is_delivered` and `is_in_flight`, and `kpi.csv` separates delivered revenue from in-flight revenue.
6. **There is no cost, discount or delivery-fee data.** Margin cannot be computed from this export, so the script counts `orders_missing_cost_data` and says so rather than inventing a number.
7. **Timestamps repeat and delivery timing is missing.** Six demo orders share the timestamp 02:31:06, and there is no `deliveredAt` or delivery duration. Orders get `timestamp_shared_orders` and `is_duplicate_timestamp`, and `deliveredAt` and `delivery_minutes` stay as empty placeholders for when the app starts recording them.

## A sample run

The export behind the dashboard: 310 orders exported, 11 cancelled orders dropped, 299 clean orders, 70,961 total revenue and a 237.33 average order value, as recorded in `cleaning_log.csv` and `kpi.csv` from that run.

## What is not in this repo

`raw/`, `clean/` and `analysis/` are excluded, and `.gitignore` keeps them out. The export holds real customer names, phone numbers, addresses and order history, and this repo is public.
