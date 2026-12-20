# -*- coding: utf-8 -*-
"""
clean_all.py -- v2 (fixed)

Cleans the Breakfast Buddy Firestore export and writes the same files the
dashboard reads:

    clean/orders.csv, clean/order_items.csv, clean/products.csv,
    clean/categories.csv, clean/cleaning_log.csv
    analysis/kpi.csv, analysis/top_products.csv, analysis/sales_by_category.csv,
    analysis/peak_hours.csv, analysis/daily_trend.csv

What v2 fixes (the 7 gaps listed in the 19-Dec report):
  1. Demo data is NEVER dropped or filtered. New columns is_demo / data_source /
     demo_evidence on orders and order_items. The isDemo column itself is left
     exactly as it came from Firestore.
  2. Categories: productCount + has_products. The 2 categories that own zero
     products are left out of categories.csv (still in raw/categories.json).
  3. Duplicate products: duplicate_group + canonicalProductId +
     productName_canonical. No product row is merged, so no dashboard number
     changes silently; the merged view is one column away.
  4. Test product (ppp / uuyyy / ooooo): is_test_product flag.
  5. Revenue by status: status_group, is_delivered, is_in_flight, plus delivered
     vs in-flight KPIs in kpi.csv.
  6. Cost / discount / delivery fee: still not in the data. The script counts
     orders_missing_cost_data and says so instead of inventing a number.
  7. Timings: deliveredAt + delivery_minutes placeholders, has_updated_at,
     timestamp_shared_orders + is_duplicate_timestamp (the 6 demo orders that
     all carry 02:31:06).

Rules kept from v1: pandas only, same file names, same column names, same
values in the original columns. Every new column is appended, nothing renamed.

Run it from inside the bb/ folder:

    python clean_all_fixed.py

Console output is English on purpose: the Windows console can crash with a
UnicodeEncodeError when Python prints Arabic. Comments are Arabic for you.
"""

import json
import os
import re

import pandas as pd

# نشتغل من فولدر السكربت نفسه مهما كان الـ working directory
try:
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
except NameError:
    pass

RAW_DIR, CLEAN_DIR, ANALYSIS_DIR = "raw", "clean", "analysis"
CAIRO_TZ = "Africa/Cairo"

if not os.path.exists(f"{RAW_DIR}/orders.json"):
    raise SystemExit(
        "raw/orders.json not found.\n"
        "Put this file inside the bb folder, next to raw/, clean/ and analysis/,\n"
        "then run it again from that folder:  python clean_all_fixed.py"
    )
for _d in (CLEAN_DIR, ANALYSIS_DIR):
    os.makedirs(_d, exist_ok=True)

# حالات الاوردر اللي لسه في الطريق (الفلوس متحصلة بس الشغل مخلصش)
IN_FLIGHT_STATUS = {"pending", "preparing", "on_the_way", "on the way",
                    "out_for_delivery", "ready"}
CANCELLED_STATUS = {"cancelled", "canceled"}

# نصوص تجريبية (اسم منتج / subCategory / وصف) زي ppp و uuyyy و ooooo
JUNK_TEXT = re.compile(r"^(p+|o+|u+y+|q+|x+|asd+|test|test[\s_-]*product|"
                       r"demo|sample|temp|tmp)$", re.IGNORECASE)

# المنتجات المكررة: productId -> (duplicate_group, canonicalProductId, canonicalName)
# ملاحظة: Croissant (65) و Butter Croissant (35) بسعرين مختلفين، فالتجميع هنا
# مقترح للمراجعة مش قرار نهائي. Pancakes و Pancakes with Honey الاتنين 70.
DUPLICATE_GROUPS = {
    "Pancakes":       ("pancakes",  "Pancakes",    "Pancakes"),
    "prod_pancakes":  ("pancakes",  "Pancakes",    "Pancakes"),
    "croissant":      ("croissant", "croissant",   "Croissant"),
    "prod_croissant": ("croissant", "croissant",   "Croissant"),
}


def load(name):
    with open(f"{RAW_DIR}/{name}.json", encoding="utf-8") as f:
        return pd.DataFrame(json.load(f))


def to_utc(v):
    # شكل 1: Firestore Timestamp خام (dict فيه _seconds)
    if isinstance(v, dict):
        secs = v.get("_seconds", v.get("seconds"))
        return pd.to_datetime(secs, unit="s", utc=True) if secs is not None else pd.NaT
    # شكل 2: نص ISO زي 2026-11-03T07:23:00Z، أو فاضي
    return pd.to_datetime(v, utc=True, errors="coerce")


def to_bool(v):
    if isinstance(v, bool):
        return v
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return False
    return str(v).strip().lower() in {"true", "1", "yes", "y"}


def is_junk_text(v):
    if not isinstance(v, str):
        return False
    s = v.strip()
    return bool(s) and bool(JUNK_TEXT.match(s))


def status_group(s):
    if s == "delivered":
        return "delivered"
    if s in IN_FLIGHT_STATUS:
        return "in_flight"
    if s in CANCELLED_STATUS:
        return "cancelled"
    return "other"


# ---------------------------------------------------------------- load raw
orders     = load("orders")
products   = load("products")
categories = load("categories")

n_raw_orders = len(orders)
n_raw_items = int(orders["items"].apply(lambda x: len(x) if isinstance(x, list) else 0).sum())

# ---------------------------------------------------------------- dates
orders["createdAt"] = orders["createdAt"].apply(to_utc)
orders["createdAt"] = pd.to_datetime(orders["createdAt"], utc=True)
orders["createdAt_cairo"] = orders["createdAt"].dt.tz_convert(CAIRO_TZ)
orders["date"] = orders["createdAt_cairo"].dt.date
orders["hour"] = orders["createdAt_cairo"].dt.hour

print("orders without a date:", int(orders["createdAt"].isna().sum()))

# ---------------------------------------------------------------- numbers
for col in ["total"]:
    orders[col] = pd.to_numeric(orders[col], errors="coerce")

bad_total = orders[orders["total"].isna()]
print("orders with unreadable total:", len(bad_total))
if len(bad_total):
    print(bad_total[["id", "customerName", "total"]])

# ---------------------------------------------------------------- drops (unchanged from v1)
n_before = len(orders)

status = orders["status"].astype(str).str.strip().str.lower()
mask_cancel  = status.isin(CANCELLED_STATUS)
mask_nodate  = orders["createdAt"].isna()
mask_nototal = orders["total"].isna()

log = {
    "orders_raw": n_raw_orders,
    "dropped_cancelled": int(mask_cancel.sum()),
    "dropped_no_date": int((mask_nodate & ~mask_cancel).sum()),
    "dropped_no_total": int((mask_nototal & ~mask_cancel & ~mask_nodate).sum()),
}

# ملحوظة: الفلتر ده بيمسك الاوردرات الملغية والناقصة بس.
# isDemo مش داخل في الفلتر ولا هيخش -- اوردرات الديمو بتفضل كلها.
orders = orders[~(mask_cancel | mask_nodate | mask_nototal)].copy()
log["orders_clean"] = len(orders)
orders["hour"] = orders["hour"].astype(int)

# ---------------------------------------------------------------- fix 1: demo flags
# isDemo بيفضل زي ما هو. العمود الجديد is_demo هو اللي بيتفلتر عليه.
orders["is_demo_flagged"] = orders["isDemo"].apply(to_bool)
pattern_demo = (
    orders["id"].astype(str).str.match(r"^demo_order", case=False)
    | orders["customerName"].astype(str).str.strip().str.lower().eq("demo customer")
)
orders["is_demo"] = orders["is_demo_flagged"] | pattern_demo
orders["data_source"] = orders["is_demo"].map({True: "demo", False: "real"})


def demo_evidence(flagged, pat):
    if flagged and pat:
        return "isDemo flag + id/customer pattern"
    if flagged:
        return "isDemo flag"
    if pat:
        return "id/customer pattern (isDemo missing)"
    return ""


orders["demo_evidence"] = [
    demo_evidence(f, p) for f, p in zip(orders["is_demo_flagged"], pattern_demo)
]

log["demo_orders_flagged_isDemo"] = int(orders["is_demo_flagged"].sum())
log["demo_orders_detected_by_pattern_only"] = int(
    (pattern_demo & ~orders["is_demo_flagged"]).sum()
)
log["demo_orders_total"] = int(orders["is_demo"].sum())
log["real_orders"] = int((~orders["is_demo"]).sum())

# ---------------------------------------------------------------- fix 5: status groups
orders["status_group"] = status.loc[orders.index].map(status_group)
orders["is_delivered"] = orders["status_group"].eq("delivered")
orders["is_in_flight"] = orders["status_group"].eq("in_flight")

log["orders_delivered"] = int(orders["is_delivered"].sum())
log["orders_in_flight"] = int(orders["is_in_flight"].sum())

# ---------------------------------------------------------------- fix 7: timings
sec = orders["createdAt"].dt.floor("s")
orders["timestamp_shared_orders"] = sec.map(sec.value_counts()).astype(int)
orders["is_duplicate_timestamp"] = orders["timestamp_shared_orders"] > 1
orders["has_updated_at"] = (
    orders["updatedAt"].notna()
    & (orders["updatedAt"].astype(str).str.strip().ne(""))
    & (orders["updatedAt"].astype(str).str.lower().ne("nan"))
)
# مكان جاهز للمستقبل: التطبيق لسه مابيسجلش وقت التسليم ولا مدة التوصيل
orders["deliveredAt"] = pd.NaT
orders["delivery_minutes"] = float("nan")

log["orders_duplicate_timestamp"] = int(orders["is_duplicate_timestamp"].sum())
log["orders_with_updatedAt"] = int(orders["has_updated_at"].sum())

# ---------------------------------------------------------------- fix 6: cost data
# subtotal == total في كل الاوردرات، ومفيش cost ولا discount ولا delivery fee.
has_cost = any(c in orders.columns for c in ["cost", "costPrice", "discount", "deliveryFee"])
log["orders_missing_cost_data"] = 0 if has_cost else len(orders)
log["orders_with_cost_data"] = len(orders) if has_cost else 0
log["orders_subtotal_differs_from_total"] = int((abs(orders["subtotal"] - orders["total"]) > 0.01).sum())
log["duplicate_order_ids"] = int(orders["id"].duplicated().sum())

# ---------------------------------------------------------------- line items
items = orders[["id", "createdAt_cairo", "items"]].explode("items")
items = items[items["items"].notna()]

detail = pd.json_normalize(items["items"].tolist())
detail.index = items.index
order_items = pd.concat(
    [items[["id", "createdAt_cairo"]].rename(columns={"id": "orderId"}), detail],
    axis=1,
).reset_index(drop=True)

for col in ["price", "quantity", "totalPrice"]:
    if col not in order_items.columns:
        order_items[col] = float("nan")
    order_items[col] = pd.to_numeric(order_items[col], errors="coerce")

missing = order_items["totalPrice"].isna()
order_items.loc[missing, "totalPrice"] = (
    order_items.loc[missing, "price"] * order_items.loc[missing, "quantity"]
)
log["items_totalPrice_computed"] = int(missing.sum())
log["items_raw"] = n_raw_items
log["items_clean"] = len(order_items)

# ---------------------------------------------------------------- fix 2: categories
cats = categories.rename(columns={"id": "categoryId", "name": "categoryName"})
prods = products.rename(columns={"id": "productId", "name": "productName_master"})

prod_count = prods.groupby("categoryId").size()
cats["productCount"] = cats["categoryId"].map(prod_count).fillna(0).astype(int)
cats["has_products"] = cats["productCount"] > 0

empty_cats = cats[~cats["has_products"]]
cats_out = cats[cats["has_products"]].copy()
log["categories_raw"] = len(cats)
log["categories_dropped_empty"] = len(empty_cats)
log["categories_clean"] = len(cats_out)

# ---------------------------------------------------------------- fix 4 + 3: products
prods = prods.merge(
    cats[["categoryId", "categoryName"]].drop_duplicates("categoryId"),
    on="categoryId", how="left",
)

junk_cols = [c for c in ["productName_master", "subCategory", "description"] if c in prods.columns]
prods["is_test_product"] = prods[junk_cols].apply(
    lambda r: any(is_junk_text(v) for v in r.values), axis=1
)
prods.loc[prods["price"].apply(lambda p: pd.notna(p) and p <= 0), "is_test_product"] = True


def dup_fields(pid, name):
    group, canon_id, canon_name = DUPLICATE_GROUPS.get(pid, ("", pid, None))
    return pd.Series({
        "duplicate_group": group,
        "canonicalProductId": canon_id,
        "productName_canonical": canon_name or name,
    })


prods = pd.concat(
    [prods, prods.apply(lambda r: dup_fields(r["productId"], r["productName_master"]), axis=1)],
    axis=1,
)

log["products_raw"] = len(prods)
log["products_test"] = int(prods["is_test_product"].sum())
log["products_in_duplicate_group"] = int(prods["duplicate_group"].ne("").sum())

# لو المنتجين في نفس المجموعة بسعرين مختلفين، الدمج محتاج قرار منك مش من الكود
_grp = prods[prods["duplicate_group"].ne("")]
_price_n = _grp.groupby("duplicate_group")["price"].nunique()
prods["duplicate_price_conflict"] = (
    prods["duplicate_group"].map(_price_n).gt(1).fillna(False).astype(bool)
)
log["duplicate_groups_price_conflict"] = int(
    prods.loc[prods["duplicate_price_conflict"], "duplicate_group"].nunique()
)

# ---------------------------------------------------------------- join items <- products
order_items = order_items.merge(
    prods[["productId", "categoryId", "categoryName", "is_test_product",
           "duplicate_group", "canonicalProductId", "productName_canonical"]],
    on="productId", how="left",
)
order_items["categoryName"] = order_items["categoryName"].fillna("Uncategorized")
order_items["is_test_product"] = order_items["is_test_product"].fillna(False).astype(bool)
order_items["duplicate_group"] = order_items["duplicate_group"].fillna("")
order_items["canonicalProductId"] = order_items["canonicalProductId"].fillna(order_items["productId"])
order_items["productName_canonical"] = order_items["productName_canonical"].fillna(order_items["productName"])

# الديمو والفلاتر تتنقل على مستوى السطر كمان عشان الداشبورد يفلتر بضغطة
demo_map = orders.set_index("id")["is_demo"]
status_map = orders.set_index("id")["status_group"]
order_items["is_demo"] = order_items["orderId"].map(demo_map).fillna(False).astype(bool)
order_items["order_status_group"] = order_items["orderId"].map(status_map)

log["items_test_product"] = int(order_items["is_test_product"].sum())
log["items_in_duplicate_group"] = int(order_items["duplicate_group"].ne("").sum())

# ---------------------------------------------------------------- write clean outputs
orders_out = orders.drop(columns=["items", "createdAt"])
orders_out["createdAt_utc"] = orders["createdAt"]
orders_out["createdAt_cairo"] = orders_out["createdAt_cairo"].dt.strftime("%Y-%m-%d %H:%M:%S")
order_items["createdAt_cairo"] = order_items["createdAt_cairo"].dt.strftime("%Y-%m-%d %H:%M:%S")

# ترتيب الأعمدة: الأصلية الأول بنفس ترتيبها، وأي عمود جديد بعده
orig_order_cols = ["userId", "paymentMethod", "subtotal", "paymentStatus", "email",
                   "total", "status", "address", "phone", "customerName", "id",
                   "updatedAt", "isDemo", "source", "createdAt_cairo", "date", "hour"]
orders_out = orders_out[orig_order_cols + [c for c in orders_out.columns if c not in orig_order_cols]]

orders_out.to_csv(f"{CLEAN_DIR}/orders.csv", index=False, encoding="utf-8-sig")
order_items.to_csv(f"{CLEAN_DIR}/order_items.csv", index=False, encoding="utf-8-sig")
prods.to_csv(f"{CLEAN_DIR}/products.csv", index=False, encoding="utf-8-sig")
cats_out.to_csv(f"{CLEAN_DIR}/categories.csv", index=False, encoding="utf-8-sig")

# ---------------------------------------------------------------- analysis outputs
delivered = orders_out[orders_out["is_delivered"]]
inflight = orders_out[orders_out["is_in_flight"]]
demo_o = orders_out[orders_out["is_demo"]]
real_o = orders_out[~orders_out["is_demo"]]

kpi = pd.DataFrame({
    "total_revenue": [orders_out["total"].sum()],
    "orders": [len(orders_out)],
    "avg_order_value": [orders_out["total"].mean()],
    "delivered_revenue": [delivered["total"].sum()],
    "in_flight_revenue": [inflight["total"].sum()],
    "delivered_orders": [len(delivered)],
    "in_flight_orders": [len(inflight)],
    "avg_order_value_delivered": [delivered["total"].mean()],
    "demo_orders": [len(demo_o)],
    "real_orders": [len(real_o)],
    "demo_revenue": [demo_o["total"].sum()],
    "real_revenue": [real_o["total"].sum()],
    "revenue_pct_demo": [demo_o["total"].sum() / orders_out["total"].sum()],
})
kpi.to_csv(f"{ANALYSIS_DIR}/kpi.csv", index=False, encoding="utf-8-sig")


def by_product(df, suffix=""):
    g = df.groupby("productName", as_index=False).agg(
        units=("quantity", "sum"), revenue=("totalPrice", "sum")
    )
    return g.rename(columns={"units": f"units{suffix}", "revenue": f"revenue{suffix}"})


top = by_product(order_items)
top = top.merge(by_product(order_items[order_items["is_demo"]], "_demo"), on="productName", how="left")
top = top.merge(by_product(order_items[~order_items["is_demo"]], "_real"), on="productName", how="left")
top[["units_demo", "revenue_demo", "units_real", "revenue_real"]] = (
    top[["units_demo", "revenue_demo", "units_real", "revenue_real"]].fillna(0)
)
top = top.merge(
    prods[["productName_master", "categoryName", "is_test_product",
           "duplicate_group", "productName_canonical"]]
    .rename(columns={"productName_master": "productName"}),
    on="productName", how="left",
)
top = top.sort_values("revenue", ascending=False)
top.to_csv(f"{ANALYSIS_DIR}/top_products.csv", index=False, encoding="utf-8-sig")

by_cat = order_items.groupby("categoryName", as_index=False).agg(
    totalPrice=("totalPrice", "sum"),
    orders=("orderId", "nunique"),
    units=("quantity", "sum"),
    revenue_demo=("totalPrice", lambda s: s[order_items.loc[s.index, "is_demo"]].sum()),
    revenue_real=("totalPrice", lambda s: s[~order_items.loc[s.index, "is_demo"]].sum()),
)
by_cat["pct_of_revenue"] = by_cat["totalPrice"] / by_cat["totalPrice"].sum()
by_cat = by_cat.sort_values("totalPrice", ascending=False)
by_cat.to_csv(f"{ANALYSIS_DIR}/sales_by_category.csv", index=False, encoding="utf-8-sig")

by_hour = orders_out.groupby("hour", as_index=False).agg(
    orders=("id", "count"),
    revenue=("total", "sum"),
    orders_excl_duplicate_timestamps=("is_duplicate_timestamp", lambda s: int((~s).sum())),
    orders_demo=("is_demo", "sum"),
)
by_hour["orders_real"] = by_hour["orders"] - by_hour["orders_demo"]
by_hour.to_csv(f"{ANALYSIS_DIR}/peak_hours.csv", index=False, encoding="utf-8-sig")

daily = orders_out.groupby("date", as_index=False).agg(
    orders=("id", "count"),
    revenue=("total", "sum"),
    revenue_delivered=("total", lambda s: s[orders_out.loc[s.index, "is_delivered"]].sum()),
    orders_demo=("is_demo", "sum"),
)
daily["orders_real"] = daily["orders"] - daily["orders_demo"]
daily.to_csv(f"{ANALYSIS_DIR}/daily_trend.csv", index=False, encoding="utf-8-sig")

# ---------------------------------------------------------------- log
log["orders_missing_delivery_time"] = len(orders_out)
log["busiest_hour"] = int(by_hour.loc[by_hour["orders"].idxmax(), "hour"])
log["busiest_hour_orders"] = int(by_hour["orders"].max())

log_series = pd.Series(log, name="count")
log_series.to_csv(f"{CLEAN_DIR}/cleaning_log.csv", header=["count"], encoding="utf-8-sig")

# ---------------------------------------------------------------- checks
raw_orders = load("orders")
raw_orders["total"] = pd.to_numeric(raw_orders["total"], errors="coerce")
raw_orders["createdAt"] = raw_orders["createdAt"].apply(to_utc)
st = raw_orders["status"].astype(str).str.strip().str.lower()
cancelled = st.isin(CANCELLED_STATUS)
no_date   = raw_orders["createdAt"].isna()

print()
print("raw total, all orders      :", raw_orders["total"].sum())
print("  - cancelled              :", raw_orders.loc[cancelled, "total"].sum())
print("  - no date (not cancelled):", raw_orders.loc[no_date & ~cancelled, "total"].sum())
expected = raw_orders.loc[~cancelled & ~no_date, "total"].sum()
print("expected clean total       :", expected)
print("actual clean total         :", orders_out["total"].sum())

assert abs(expected - orders_out["total"].sum()) < 0.01, "totals do not match"
assert len(orders_out) == log["orders_clean"]
assert len(orders_out) == n_raw_orders - log["dropped_cancelled"] - log["dropped_no_date"] - log["dropped_no_total"], "an order disappeared"
assert order_items["orderId"].isin(orders_out["id"]).all()
assert order_items["totalPrice"].notna().all()
assert orders_out["is_demo"].notna().all()
assert int(orders_out["is_demo"].sum()) == log["demo_orders_total"]
diff = order_items["totalPrice"].sum() - orders_out["total"].sum()
print("items sum - orders sum:", round(diff, 2))

orphans = set(orders_out["id"]) - set(order_items["orderId"])
if orphans:
    print("WARNING: orders with no line items:", len(orphans))

# ---------------------------------------------------------------- summary
demo_flag_kept = int(orders_out["is_demo_flagged"].sum())
pattern_only = int((orders_out["is_demo"] & ~orders_out["is_demo_flagged"]).sum())

print()
print("=" * 62)
print(" BREAKFAST BUDDY - CLEANING SUMMARY (v2)")
print("=" * 62)
print(f" orders raw ................. {n_raw_orders}")
print(f"   dropped cancelled ........ {log['dropped_cancelled']}")
print(f"   dropped no date .......... {log['dropped_no_date']}")
print(f"   dropped no total ......... {log['dropped_no_total']}")
print(f"   dropped because isDemo ... 0   <- demo is never dropped")
print(f" orders clean ............... {len(orders_out)}")
print(f"   demo (isDemo flag) ....... {demo_flag_kept}")
print(f"   demo (pattern only) ...... {pattern_only}  (demo_order_* ids / Demo Customer)")
print(f"   demo total ............... {log['demo_orders_total']}")
print(f"   real ..................... {log['real_orders']}")
print(f" line items raw ............. {n_raw_items}")
print(f" line items clean ........... {len(order_items)}")
print(f"   totalPrice computed ...... {log['items_totalPrice_computed']}")
print(f" categories ................. {log['categories_raw']} -> {log['categories_clean']}"
      f"  (dropped {log['categories_dropped_empty']} with 0 products)")
for _, r in empty_cats.iterrows():
    print(f"     - {r['categoryName']} ({r['categoryId']}) 0 products")
print(f" products ................... {log['products_raw']}")
print(f"   flagged as test ......... {log['products_test']}")
print(f"   in a duplicate group .... {log['products_in_duplicate_group']}")
print(f" orders delivered ........... {log['orders_delivered']}  revenue {delivered['total'].sum():,.0f}")
print(f" orders in flight ........... {log['orders_in_flight']}  revenue {inflight['total'].sum():,.0f}")
print(f" orders with cost data ...... {log['orders_with_cost_data']}  (missing {log['orders_missing_cost_data']})")
print(f" orders sharing a timestamp . {log['orders_duplicate_timestamp']}")
print(f" orders with updatedAt ...... {log['orders_with_updatedAt']}")
print(f" subtotal != total .......... {log['orders_subtotal_differs_from_total']}")
print(f" duplicate order ids ........ {log['duplicate_order_ids']}")
print(f" busiest hour ............... {log['busiest_hour']}:00 "
      f"({log['busiest_hour_orders']} orders)")
print(f" total revenue .............. {orders_out['total'].sum():,.0f}")
print(f" demo revenue ............... {demo_o['total'].sum():,.0f} "
      f"({demo_o['total'].sum() / orders_out['total'].sum():.1%})")
print(f" real revenue ............... {real_o['total'].sum():,.0f}")
print("=" * 62)
print()

print("test product lines:")
print(order_items.loc[order_items["is_test_product"], ["productName", "productId"]]
      .drop_duplicates().to_string(index=False))
print()
print("duplicate groups (revenue is NOT merged in the files):")
dups = (order_items[order_items["duplicate_group"].ne("")]
        .groupby(["duplicate_group", "productName"], as_index=False)
        .agg(units=("quantity", "sum"), revenue=("totalPrice", "sum")))
print(dups.to_string(index=False))
conflict = prods.loc[prods["duplicate_price_conflict"], ["productName_master", "price"]]
if len(conflict):
    print()
    print("duplicate groups with DIFFERENT prices (merging them needs your decision):")
    print(conflict.to_string(index=False))
print()
print("demo vs real per order status:")
print(pd.crosstab(orders_out["status"], orders_out["data_source"]).to_string())
print()
print("OK - every check passed")
