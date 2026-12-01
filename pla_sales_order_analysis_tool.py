import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
import io
import re

# ------------------------------------------------
# Page Config & Dark Theme Styling
# ------------------------------------------------
st.set_page_config(page_title="Sales Order Book & Delivery Lead Time Diagnostics", page_icon="📦", layout="wide")

def style_plotly_fig(fig, height=550):
    fig.update_layout(
        height=height,
        plot_bgcolor='#0E1117',
        paper_bgcolor='#0E1117',
        font=dict(color='white'),
        title_font=dict(color='white'),
        title=dict(y=0.96, x=0.01, xanchor="left", yanchor="top"),
        legend=dict(
            font=dict(color='white', size=11),
            orientation="h",
            yanchor="top",
            y=-0.22,
            xanchor="center",
            x=0.5
        ),
        margin=dict(l=20, r=20, t=60, b=140)
    )
    fig.update_xaxes(showline=True, linewidth=1, linecolor='gray', gridcolor='#2b2b2b')
    fig.update_yaxes(showline=True, linewidth=1, linecolor='gray', gridcolor='#2b2b2b', rangemode="tozero")
    return fig

# ------------------------------------------------
# Tally Sales Order Book Parser (7-Col & 9-Col Unified)
# ------------------------------------------------
def parse_sales_order_book(uploaded_file):
    if uploaded_file.name.endswith('.csv'):
        raw_df = pd.read_csv(uploaded_file, header=None)
    else:
        raw_df = pd.read_excel(uploaded_file, header=None)

    # Locate the table header row dynamically and detect column layout
    header_idx = None
    col_map = None

    for idx, row in raw_df.iterrows():
        c0 = str(row[0]).strip() if pd.notna(row[0]) else ""
        c1 = str(row[1]).strip() if pd.notna(row[1]) else ""
        c2 = str(row[2]).strip() if pd.notna(row[2]) else ""
        if c0 == "Date" and (c1 == "Order Number" or c1 == "Order"):
            header_idx = idx
            if "Dispatch" in c2 or raw_df.shape[1] >= 9:
                col_map = {
                    "format": "9-col",
                    "date": 0, "order_ref": 1, "disp_date": 2,
                    "party": 3, "item": 4, "ordered": 5,
                    "pending": 6, "due": 7, "overdue": 8
                }
            else:
                col_map = {
                    "format": "7-col",
                    "date": 0, "order_ref": 1, "disp_date": None,
                    "party": 2, "item": 3, "ordered": 4,
                    "pending": 5, "due": 6, "overdue": None
                }
            break

    if header_idx is None or col_map is None:
        raise ValueError("Could not locate standard Tally 'Date' and 'Order / Order Number' headers in the uploaded sheet.")

    records = []
    current_order = None
    current_section = "Outstanding"

    for idx in range(header_idx + 1, len(raw_df)):
        row = raw_df.iloc[idx]
        c0 = row[col_map["date"]]
        c1 = str(row[col_map["order_ref"]]).strip() if pd.notna(row[col_map["order_ref"]]) else ""
        s0 = str(c0).strip() if pd.notna(c0) else ""

        # Skip blank rows, section banners, repeated headers, and totals
        if s0 == "" and c1 == "":
            continue
        if "Sales Orders Outstanding" in s0:
            current_section = "Outstanding"
            continue
        if "Sales Orders Cleared" in s0:
            current_section = "Cleared"
            continue
        if s0 == "Date" and (c1 == "Order" or c1 == "Order Number"):
            continue
        if s0 == "" and c1 == "Number":
            continue
        if re.match(r'^\d{1,2}-[A-Za-z]{3}-\d{2,4}\s+to\s+', s0):
            continue
        if s0 in ("Total", "Grand Total"):
            continue

        party_val = str(row[col_map["party"]]).strip() if pd.notna(row[col_map["party"]]) else ""
        item_val = row[col_map["item"]]
        ordered_val = row[col_map["ordered"]]
        pending_val = row[col_map["pending"]]
        due_val = row[col_map["due"]]

        is_sub_voucher = (
            c1.startswith("Sales Order")
            or c1 in ("Delivery Note", "GST Sales", "Credit Note", "Sales Return")
        )
        is_numeric_ordered = pd.notna(ordered_val) and isinstance(ordered_val, (int, float, np.number))

        # Master Order Line (note: in 'Sales Orders Cleared:', Balance/Pending is NaN -> 0.0)
        if not is_sub_voucher and is_numeric_ordered and party_val != "":
            if current_order is not None:
                records.append(current_order)

            order_date = pd.to_datetime(c0, errors='coerce')
            due_date = pd.to_datetime(due_val, errors='coerce') if pd.notna(due_val) else pd.NaT

            overdue_days = 0
            if col_map["overdue"] is not None and pd.notna(row[col_map["overdue"]]):
                overdue_match = re.search(r'(\d+)', str(row[col_map["overdue"]]))
                overdue_days = int(overdue_match.group(1)) if overdue_match else 0

            ordered_qty = float(ordered_val)
            pending_qty = float(pending_val) if pd.notna(pending_val) else 0.0

            current_order = {
                "Section": current_section,
                "Order Date": order_date,
                "PO / Order Ref": c1,
                "SO Number": c1 if c1.startswith("SO/") else "",
                "Party Name": party_val,
                "Item Name": str(item_val).strip() if pd.notna(item_val) else "",
                "Ordered Qty": ordered_qty,
                "Pending Qty": pending_qty,
                "Due Date": due_date,
                "Report Overdue Days": overdue_days,
                "Dispatches": []
            }
        elif not is_sub_voucher and not is_numeric_ordered:
            # Close previous order if Tally emitted a blank/corrupt line without Ordered Qty
            if current_order is not None:
                records.append(current_order)
                current_order = None
        elif current_order is not None and is_sub_voucher:
            sub_date = pd.to_datetime(c0, errors='coerce') if pd.notna(c0) else pd.NaT
            if c1.startswith("Sales Order"):
                if party_val:
                    current_order["SO Number"] = party_val
            elif c1 == "GST Sales":
                disp_date = (
                    pd.to_datetime(row[col_map["disp_date"]], errors='coerce')
                    if col_map["disp_date"] is not None and pd.notna(row[col_map["disp_date"]])
                    else sub_date
                )
                qty = abs(float(item_val)) if pd.notna(item_val) and isinstance(item_val, (int, float, np.number)) else 0.0
                current_order["Dispatches"].append({
                    "date": disp_date,
                    "qty": qty,
                    "invoice": party_val
                })
            elif c1 == "Delivery Note":
                # In 7-col Cleared exports, Tally often places Due Date on the Delivery Note row
                if pd.isna(current_order["Due Date"]) and pd.notna(due_val):
                    cand_due = pd.to_datetime(due_val, errors='coerce')
                    if pd.notna(cand_due):
                        current_order["Due Date"] = cand_due

    if current_order is not None:
        records.append(current_order)

    # Deduplicate overlapping pasted export blocks while preserving distinct lines
    seen_keys = {}
    deduped_records = []
    for r in records:
        disp_sig = tuple((str(d["date"]), d["invoice"], d["qty"]) for d in r["Dispatches"])
        dedup_key = (
            str(r["Order Date"]),
            r["PO / Order Ref"],
            r["SO Number"],
            r["Party Name"],
            r["Item Name"],
            r["Ordered Qty"],
            disp_sig
        )
        if dedup_key in seen_keys:
            existing_idx = seen_keys[dedup_key]
            if pd.isna(deduped_records[existing_idx]["Due Date"]) and pd.notna(r["Due Date"]):
                deduped_records[existing_idx]["Due Date"] = r["Due Date"]
            continue
        seen_keys[dedup_key] = len(deduped_records)
        deduped_records.append(r)

    # Flatten into Order-Level & Dispatch-Level DataFrames
    order_rows = []
    dispatch_rows = []

    for line_idx, r in enumerate(deduped_records, start=1):
        dispatches = sorted(r["Dispatches"], key=lambda x: x["date"]) if r["Dispatches"] else []
        dispatched_qty = sum(d["qty"] for d in dispatches)
        fill_pct = (dispatched_qty / r["Ordered Qty"] * 100) if r["Ordered Qty"] > 0 else 0.0

        first_disp_date = dispatches[0]["date"] if dispatches else pd.NaT
        last_disp_date = dispatches[-1]["date"] if dispatches else pd.NaT

        days_to_first_partial = (first_disp_date - r["Order Date"]).days if pd.notna(first_disp_date) and pd.notna(r["Order Date"]) else np.nan
        days_to_latest_dispatch = (last_disp_date - r["Order Date"]).days if pd.notna(last_disp_date) and pd.notna(r["Order Date"]) else np.nan

        if r["Pending Qty"] == 0 and dispatched_qty > 0:
            status = "Completed"
            days_to_complete = days_to_latest_dispatch
        elif r["Pending Qty"] == 0 and dispatched_qty == 0:
            status = "Pre-Closed / Cancelled"
            days_to_complete = np.nan
        elif dispatched_qty > 0:
            status = "Partially Delivered"
            days_to_complete = np.nan
        else:
            status = "Unfulfilled (Pending)"
            days_to_complete = np.nan

        party_lower = r["Party Name"].lower()
        account_tag = "PLA" if "pla " in party_lower or party_lower.startswith("pla") else ("PA" if "pa " in party_lower or party_lower.startswith("pa") else "Standard")

        order_rows.append({
            "Line_ID": line_idx,
            "Section": r["Section"],
            "Order Date": r["Order Date"],
            "SO Number": r["SO Number"] if r["SO Number"] else r["PO / Order Ref"],
            "PO / Order Ref": r["PO / Order Ref"],
            "Party Name": r["Party Name"],
            "Account Tag": account_tag,
            "Item Name": r["Item Name"],
            "Ordered Qty": r["Ordered Qty"],
            "Dispatched Qty": dispatched_qty,
            "Pending Qty": r["Pending Qty"],
            "Fill %": round(fill_pct, 1),
            "Status": status,
            "Dispatch Count": len(dispatches),
            "Due Date": r["Due Date"],
            "First Dispatch Date": first_disp_date,
            "Latest Dispatch Date": last_disp_date,
            "Days to 1st Partial Delivery": days_to_first_partial,
            "Days to Latest Dispatch": days_to_latest_dispatch,
            "Days to Complete Delivery": days_to_complete,
            "Report Overdue Days": r["Report Overdue Days"]
        })

        cum_qty = 0.0
        for idx_d, d in enumerate(dispatches, start=1):
            cum_qty += d["qty"]
            tranche_days = (d["date"] - r["Order Date"]).days if pd.notna(d["date"]) and pd.notna(r["Order Date"]) else np.nan
            dispatch_rows.append({
                "Line_ID": line_idx,
                "SO Number": r["SO Number"] if r["SO Number"] else r["PO / Order Ref"],
                "PO / Order Ref": r["PO / Order Ref"],
                "Party Name": r["Party Name"],
                "Item Name": r["Item Name"],
                "Order Date": r["Order Date"],
                "Due Date": r["Due Date"],
                "Tranche #": idx_d,
                "Invoice Ref": d["invoice"],
                "Dispatch Date": d["date"],
                "Dispatched Qty": d["qty"],
                "Cumulative Dispatched": cum_qty,
                "Ordered Qty": r["Ordered Qty"],
                "Cumulative Fill %": round((cum_qty / r["Ordered Qty"] * 100), 1) if r["Ordered Qty"] > 0 else 0.0,
                "Days from Order to Dispatch": tranche_days,
                "On-Time vs Due Date": (
                    "No Due Date" if pd.isna(r["Due Date"])
                    else ("On-Time" if d["date"] <= r["Due Date"] else "Late")
                )
            })

    return pd.DataFrame(order_rows), pd.DataFrame(dispatch_rows)

# ------------------------------------------------
# Daily Pending Order Aging Calculator
# ------------------------------------------------
def parse_custom_breakpoints(raw_str):
    parts = [p.strip() for p in raw_str.split(",") if p.strip() != ""]
    if not parts:
        return None
    nums = sorted(set(int(p) for p in parts))
    if any(n < 0 for n in nums):
        return None
    if nums[0] != 0:
        nums = [0] + nums
    if len(nums) < 2:
        return None
    return nums

def compute_daily_pending_aging(df_orders, df_dispatches, mode="Fixed Interval", window_size=7, custom_breaks=None):
    # Exclude Pre-Closed / Cancelled orders (0 dispatches & 0 pending) from open backlog aging
    valid_orders = df_orders[
        df_orders["Order Date"].notna() & (df_orders["Status"] != "Pre-Closed / Cancelled")
    ].copy()
    if valid_orders.empty:
        return pd.DataFrame(), []

    start_date = valid_orders["Order Date"].min()
    inferred_as_of = (valid_orders["Due Date"] + pd.to_timedelta(valid_orders["Report Overdue Days"], unit="D")).max()
    candidate_ends = [valid_orders["Order Date"].max(), valid_orders["Due Date"].max(), inferred_as_of]
    if not df_dispatches.empty:
        candidate_ends.append(df_dispatches["Dispatch Date"].max())
    end_date = max([d for d in candidate_ends if pd.notna(d)])

    all_dates = pd.date_range(start=start_date, end=end_date, freq="D")

    disp_by_line = {}
    if not df_dispatches.empty:
        for line_id, grp in df_dispatches.groupby("Line_ID"):
            disp_by_line[line_id] = list(zip(grp["Dispatch Date"].values, grp["Dispatched Qty"].values))

    if mode == "Custom Breakpoints" and custom_breaks and len(custom_breaks) >= 2:
        bucket_labels = []
        bounds = []
        for i in range(len(custom_breaks) - 1):
            low = 0 if i == 0 else custom_breaks[i] + 1
            high = custom_breaks[i + 1]
            lbl = f"{low}-{high} Days" if low <= high else f"{high} Days"
            bucket_labels.append(lbl)
            bounds.append((low, high, lbl))
        overflow_lbl = f"> {custom_breaks[-1]} Days"
        bucket_labels.append(overflow_lbl)

        def get_bucket_label(age_days):
            for low, high, lbl in bounds:
                if age_days <= high:
                    return lbl
            return overflow_lbl
    else:
        max_possible_age = max(0, (end_date - start_date).days)
        num_buckets = (max_possible_age // window_size) + 1
        bucket_labels = []
        for b in range(num_buckets):
            low = 0 if b == 0 else b * window_size + 1
            high = (b + 1) * window_size
            bucket_labels.append(f"{low}-{high} Days")

        def get_bucket_label(age_days):
            if age_days <= window_size:
                b_idx = 0
            else:
                b_idx = (age_days - 1) // window_size
            b_idx = min(b_idx, len(bucket_labels) - 1)
            return bucket_labels[b_idx]

    daily_records = []
    for current_day in all_dates:
        bucket_totals = {lbl: 0.0 for lbl in bucket_labels}
        for _, row in valid_orders.iterrows():
            o_date = row["Order Date"]
            if o_date <= current_day:
                line_id = row["Line_ID"]
                dispatched_so_far = 0.0
                if line_id in disp_by_line:
                    for d_date, d_qty in disp_by_line[line_id]:
                        if pd.Timestamp(d_date) <= current_day:
                            dispatched_so_far += d_qty
                pending_on_day = max(0.0, row["Ordered Qty"] - dispatched_so_far)
                if pending_on_day > 0:
                    age_days = (current_day - o_date).days
                    lbl = get_bucket_label(age_days)
                    bucket_totals[lbl] += pending_on_day

        for lbl in bucket_labels:
            daily_records.append({
                "Date": current_day,
                "Date_Str": current_day.strftime("%Y-%m-%d"),
                "Pending Window": lbl,
                "Pending Qty": bucket_totals[lbl]
            })

    df_aging = pd.DataFrame(daily_records)
    active_buckets = [
        lbl for lbl in bucket_labels
        if df_aging[df_aging["Pending Window"] == lbl]["Pending Qty"].sum() > 0
    ]
    df_aging = df_aging[df_aging["Pending Window"].isin(active_buckets)]
    return df_aging, active_buckets

# ------------------------------------------------
# Main UI
# ------------------------------------------------
st.title("📦 Sales Order Book & Delivery Lead Time Diagnostics")
st.write("Upload a Tally Sales Order Book export (Outstanding, Cleared, or Combined) to track Party Accounts, SKU-wise order books, payment due schedules, pending order aging, and delivery durations.")

uploaded_file = st.file_uploader("Upload Sales Order Book (Excel or CSV)", type=["xlsx", "xls", "csv"])

if uploaded_file is not None:
    try:
        df_orders, df_dispatches = parse_sales_order_book(uploaded_file)

        if df_orders.empty:
            st.warning("No order records were extracted from the file.")
            st.stop()

        # ------------------------------------------------
        # Sidebar Filters
        # ------------------------------------------------
        st.sidebar.header("Filter Order Book")

        sections = ["All Sections"] + sorted(df_orders["Section"].unique().tolist())
        selected_section = st.sidebar.selectbox("Tally Export Section", sections)

        parties = ["All Parties"] + sorted(df_orders["Party Name"].unique().tolist())
        selected_party = st.sidebar.selectbox("Party Name (Customer / PA / PLA)", parties)

        statuses = ["All Statuses"] + sorted(df_orders["Status"].unique().tolist())
        selected_status = st.sidebar.selectbox("Fulfillment Status", statuses)

        items = ["All Items"] + sorted(df_orders["Item Name"].unique().tolist())
        selected_item = st.sidebar.selectbox("Item / SKU", items)

        # Apply Filters
        filtered_orders = df_orders.copy()
        if selected_section != "All Sections":
            filtered_orders = filtered_orders[filtered_orders["Section"] == selected_section]
        if selected_party != "All Parties":
            filtered_orders = filtered_orders[filtered_orders["Party Name"] == selected_party]
        if selected_status != "All Statuses":
            filtered_orders = filtered_orders[filtered_orders["Status"] == selected_status]
        if selected_item != "All Items":
            filtered_orders = filtered_orders[filtered_orders["Item Name"] == selected_item]

        filtered_dispatches = df_dispatches.copy()
        if not filtered_dispatches.empty:
            valid_line_ids = filtered_orders["Line_ID"].unique()
            filtered_dispatches = filtered_dispatches[filtered_dispatches["Line_ID"].isin(valid_line_ids)]

        # ------------------------------------------------
        # Top-Level KPIs
        # ------------------------------------------------
        st.subheader("Fulfillment & Lead Time Summary")

        total_order_lines = len(filtered_orders)
        total_ordered_units = filtered_orders["Ordered Qty"].sum()
        total_dispatched_units = filtered_orders["Dispatched Qty"].sum()
        overall_unit_fill = (total_dispatched_units / total_ordered_units * 100) if total_ordered_units > 0 else 0.0

        completed_count = (filtered_orders["Status"] == "Completed").sum()
        partial_count = (filtered_orders["Status"] == "Partially Delivered").sum()
        unfulfilled_count = (filtered_orders["Status"] == "Unfulfilled (Pending)").sum()
        preclosed_count = (filtered_orders["Status"] == "Pre-Closed / Cancelled").sum()

        avg_days_first_partial = filtered_orders["Days to 1st Partial Delivery"].mean()
        avg_days_latest_disp = filtered_orders["Days to Latest Dispatch"].mean()
        avg_days_complete = filtered_orders["Days to Complete Delivery"].mean()

        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("Total Order Lines", total_order_lines)
        k2.metric("Unit Fill Rate", f"{round(overall_unit_fill, 1)}%", f"{int(total_dispatched_units):,} / {int(total_ordered_units):,} units")
        k3.metric("Avg Days to 1st Partial", f"{round(avg_days_first_partial, 1)} d" if pd.notna(avg_days_first_partial) else "N/A")
        k4.metric("Avg Days to Latest Dispatch", f"{round(avg_days_latest_disp, 1)} d" if pd.notna(avg_days_latest_disp) else "N/A")
        k5.metric("Avg Days to Complete", f"{round(avg_days_complete, 1)} d" if pd.notna(avg_days_complete) else "0 Completed")

        s1, s2, s3, s4, s5 = st.columns(5)
        s1.metric("Completed Orders", completed_count)
        s2.metric("Partially Delivered", partial_count)
        s3.metric("Unfulfilled (0% Disp)", unfulfilled_count)
        s4.metric("Pre-Closed / Cancelled", preclosed_count)
        s5.metric("Distinct SKUs in Book", filtered_orders["Item Name"].nunique())

        st.divider()

        # ------------------------------------------------
        # Section: Daily Pending Order Aging Over Time
        # ------------------------------------------------
        st.subheader("Daily Pending Order Aging Over Time")
        st.markdown("Tracks total open pending quantity on every calendar date, color-coded by how many days each order has been waiting since its PO / Order Date.")

        col_w1, col_w2, col_w3, col_w4 = st.columns([1.1, 1.3, 1.3, 1.3])
        with col_w1:
            window_mode = st.radio(
                "Aging Window Mode",
                ["Fixed Interval", "Custom Breakpoints"],
                horizontal=True,
                key="aging_window_mode"
            )

        with col_w2:
            if window_mode == "Fixed Interval":
                pending_window = st.number_input(
                    "Pending Aging Window (Days)",
                    min_value=1,
                    max_value=90,
                    value=6,
                    step=1,
                    help="E.g., 6 groups open orders into 0-6 Days, 7-12 Days, 13-18 Days, etc."
                )
                custom_breaks = None
                window_title_tag = f"{int(pending_window)}-Day Windows"
            else:
                custom_input = st.text_input(
                    "Custom Breakpoints (comma-separated)",
                    value="0,6,10,12,15",
                    help="E.g., 0,6,10,12,15 creates buckets: 0-6 Days, 7-10 Days, 11-12 Days, 13-15 Days, and > 15 Days."
                )
                custom_breaks = parse_custom_breakpoints(custom_input)
                pending_window = 6
                if custom_breaks is None:
                    st.warning("Invalid format. Enter ascending non-negative integers separated by commas (e.g., 0,6,10,12,15). Falling back to 6-day fixed window.")
                    window_mode = "Fixed Interval"
                    window_title_tag = "6-Day Windows"
                else:
                    window_title_tag = f"Custom Windows ({','.join(map(str, custom_breaks))})"

        with col_w3:
            aging_customer_options = ["All Customers"] + sorted(filtered_orders["Party Name"].unique().tolist())
            selected_aging_customer = st.selectbox(
                "Filter Aging Chart by Customer",
                aging_customer_options,
                key="aging_customer_selector"
            )

        with col_w4:
            aging_sku_options = ["All SKUs"] + sorted(
                (
                    filtered_orders[filtered_orders["Party Name"] == selected_aging_customer]
                    if selected_aging_customer != "All Customers"
                    else filtered_orders
                )["Item Name"].unique().tolist()
            )
            selected_aging_sku = st.selectbox(
                "Filter Aging Chart by SKU",
                aging_sku_options,
                key="aging_sku_selector"
            )

        aging_orders_subset = filtered_orders.copy()
        aging_dispatches_subset = filtered_dispatches.copy()
        if selected_aging_customer != "All Customers":
            aging_orders_subset = aging_orders_subset[aging_orders_subset["Party Name"] == selected_aging_customer]
        if selected_aging_sku != "All SKUs":
            aging_orders_subset = aging_orders_subset[aging_orders_subset["Item Name"] == selected_aging_sku]
        if not aging_dispatches_subset.empty:
            aging_dispatches_subset = aging_dispatches_subset[
                aging_dispatches_subset["Line_ID"].isin(aging_orders_subset["Line_ID"].unique())
            ]

        df_aging, active_buckets = compute_daily_pending_aging(
            aging_orders_subset,
            aging_dispatches_subset,
            mode=window_mode,
            window_size=int(pending_window),
            custom_breaks=custom_breaks
        )

        if not df_aging.empty and active_buckets:
            aging_colors = [
                "#00cc96",  # Bucket 1 - Fresh Green
                "#3399ff",  # Bucket 2 - Blue
                "#ffd166",  # Bucket 3 - Yellow
                "#ff9f1c",  # Bucket 4 - Orange
                "#ff595e",  # Bucket 5 - Coral Red
                "#d90429",  # Bucket 6 - Deep Red
                "#9b5de5",  # Bucket 7+ - Purple
                "#f15bb5"   # Bucket 8+ - Magenta
            ]

            fig_aging = go.Figure()
            for idx_b, bucket in enumerate(active_buckets):
                sub_b = df_aging[df_aging["Pending Window"] == bucket]
                color_b = aging_colors[idx_b % len(aging_colors)]
                fig_aging.add_trace(go.Bar(
                    x=sub_b["Date_Str"],
                    y=sub_b["Pending Qty"],
                    name=bucket,
                    marker_color=color_b,
                    hovertemplate=f"<b>Date:</b> %{{x}}<br><b>Age Bucket:</b> {bucket}<br><b>Pending Qty:</b> %{{y:,.0f}}<extra></extra>"
                ))

            filter_tags = []
            if selected_aging_customer != "All Customers":
                filter_tags.append(selected_aging_customer)
            if selected_aging_sku != "All SKUs":
                filter_tags.append(selected_aging_sku)
            filter_suffix = f" — {' | '.join(filter_tags)}" if filter_tags else ""
            fig_aging.update_layout(
                barmode="stack",
                title=f"Daily Open Pending Quantity by Order Age ({window_title_tag}){filter_suffix}",
                xaxis_title="Calendar Date",
                yaxis_title="Open Pending Quantity (Units)",
                xaxis=dict(type="category")
            )
            fig_aging = style_plotly_fig(fig_aging, height=620)
            st.plotly_chart(fig_aging, use_container_width=True)

            with st.expander("View Daily Pending Aging Breakdown Table"):
                pivot_aging = (
                    df_aging.pivot(index="Date_Str", columns="Pending Window", values="Pending Qty")
                    .reindex(columns=active_buckets)
                    .fillna(0)
                    .reset_index()
                    .rename(columns={"Date_Str": "Date"})
                )
                pivot_aging["Total Pending Qty"] = pivot_aging[active_buckets].sum(axis=1)
                st.dataframe(pivot_aging, use_container_width=True, hide_index=True)
        else:
            st.info("No pending order timeline available for the current filter selection.")

        st.divider()

        # ------------------------------------------------
        # Section: Order Book by SKU
        # ------------------------------------------------
        st.subheader("Order Book by SKU")

        sku_summary = filtered_orders.groupby("Item Name", as_index=False).agg(
            Order_Lines=("SO Number", "count"),
            Distinct_Parties=("Party Name", "nunique"),
            Total_Ordered_Qty=("Ordered Qty", "sum"),
            Total_Dispatched_Qty=("Dispatched Qty", "sum"),
            Total_Pending_Qty=("Pending Qty", "sum"),
            Earliest_Due_Date=("Due Date", "min"),
            Latest_Due_Date=("Due Date", "max"),
            Avg_Days_to_1st_Partial=("Days to 1st Partial Delivery", "mean"),
            Avg_Days_to_Complete=("Days to Complete Delivery", "mean")
        ).sort_values(by=["Total_Pending_Qty", "Total_Ordered_Qty"], ascending=[False, False])

        sku_summary["Fill Rate %"] = np.where(
            sku_summary["Total_Ordered_Qty"] > 0,
            np.round(sku_summary["Total_Dispatched_Qty"] / sku_summary["Total_Ordered_Qty"] * 100, 1),
            0.0
        )
        sku_summary["Avg_Days_to_1st_Partial"] = sku_summary["Avg_Days_to_1st_Partial"].round(1)
        sku_summary["Avg_Days_to_Complete"] = sku_summary["Avg_Days_to_Complete"].round(1)

        # Show Top 30 SKUs in chart if SKU list is large so labels stay crisp
        sku_chart_df = sku_summary.head(30)
        chart_title_sku = (
            f"Dispatched vs. Pending Quantity by SKU (Top {len(sku_chart_df)} of {len(sku_summary)} SKUs)"
            if len(sku_summary) > 30
            else "Dispatched vs. Pending Quantity by SKU"
        )

        fig_sku = go.Figure()
        fig_sku.add_trace(go.Bar(
            y=sku_chart_df["Item Name"],
            x=sku_chart_df["Total_Dispatched_Qty"],
            name="Dispatched Qty",
            orientation="h",
            marker_color="#00cc96"
        ))
        fig_sku.add_trace(go.Bar(
            y=sku_chart_df["Item Name"],
            x=sku_chart_df["Total_Pending_Qty"],
            name="Pending Qty",
            orientation="h",
            marker_color="#3399ff"
        ))
        sku_height = max(550, len(sku_chart_df) * 28 + 180)
        fig_sku.update_layout(
            barmode="stack",
            title=chart_title_sku,
            xaxis_title="Units",
            yaxis_title="SKU / Item Name",
            yaxis=dict(autorange="reversed")
        )
        fig_sku = style_plotly_fig(fig_sku, height=sku_height)
        st.plotly_chart(fig_sku, use_container_width=True)

        sku_display = sku_summary.copy()
        sku_display["Earliest_Due_Date"] = sku_display["Earliest_Due_Date"].dt.strftime("%Y-%m-%d").fillna("-")
        sku_display["Latest_Due_Date"] = sku_display["Latest_Due_Date"].dt.strftime("%Y-%m-%d").fillna("-")
        st.dataframe(sku_display, use_container_width=True, hide_index=True)

        st.divider()

        # ------------------------------------------------
        # Section: Stacked Timeline Charts (PO Date by SKU & Payment Due Date by Customer)
        # ------------------------------------------------
        st.subheader("Order Volume Timeline & Payment Due Schedule (Stacked Bar Charts)")

        c_opt1, c_opt2 = st.columns(2)
        with c_opt1:
            qty_metric = st.radio(
                "Quantity Metric to Plot:",
                ["Ordered Qty", "Pending Qty"],
                horizontal=True,
                key="timeline_qty_metric"
            )
        with c_opt2:
            date_axis_choice = st.radio(
                "Timeline View:",
                ["PO Date (by SKU) & Payment Due Date (by Customer)", "Payment Due Date Schedule Only (by Customer)"],
                horizontal=True,
                key="timeline_axis_choice"
            )

        palette = (
            px.colors.qualitative.Plotly
            + px.colors.qualitative.Set2
            + px.colors.qualitative.Pastel
            + px.colors.qualitative.Bold
        )
        unique_skus = sorted(filtered_orders["Item Name"].unique().tolist())
        sku_color_map = {sku: palette[i % len(palette)] for i, sku in enumerate(unique_skus)}

        unique_customers = sorted(filtered_orders["Party Name"].unique().tolist())
        customer_color_map = {cust: palette[i % len(palette)] for i, cust in enumerate(unique_customers)}

        def build_customer_due_chart(df_source, metric):
            due_grouped = (
                df_source.dropna(subset=["Due Date"])
                .groupby(["Due Date", "Party Name"], as_index=False)[metric]
                .sum()
                .sort_values(by="Due Date")
            )
            due_grouped = due_grouped[due_grouped[metric] > 0]
            due_grouped["Due_Date_Str"] = due_grouped["Due Date"].dt.strftime("%Y-%m-%d")

            fig_c = go.Figure()
            for cust in unique_customers:
                sub = due_grouped[due_grouped["Party Name"] == cust]
                if not sub.empty:
                    fig_c.add_trace(go.Bar(
                        x=sub["Due_Date_Str"],
                        y=sub[metric],
                        name=cust,
                        marker_color=customer_color_map[cust],
                        hovertemplate=f"<b>Customer:</b> {cust}<br><b>Payment Due Date:</b> %{{x}}<br><b>{metric}:</b> %{{y:,.0f}}<extra></extra>"
                    ))

            fig_c.update_layout(
                barmode="stack",
                title=f"{metric} Due on Each Payment Due Date (Stacked by Customer)",
                xaxis_title="Payment Due Date",
                yaxis_title=metric,
                xaxis=dict(type="category")
            )
            return style_plotly_fig(fig_c, height=680)

        if date_axis_choice == "PO Date (by SKU) & Payment Due Date (by Customer)":
            po_grouped = (
                filtered_orders.dropna(subset=["Order Date"])
                .groupby(["Order Date", "Item Name"], as_index=False)[qty_metric]
                .sum()
                .sort_values(by="Order Date")
            )
            po_grouped = po_grouped[po_grouped[qty_metric] > 0]
            po_grouped["Date_Str"] = po_grouped["Order Date"].dt.strftime("%Y-%m-%d")

            fig_po = go.Figure()
            for sku in unique_skus:
                sub = po_grouped[po_grouped["Item Name"] == sku]
                if not sub.empty:
                    fig_po.add_trace(go.Bar(
                        x=sub["Date_Str"],
                        y=sub[qty_metric],
                        name=sku,
                        marker_color=sku_color_map[sku],
                        hovertemplate=f"<b>SKU:</b> {sku}<br><b>PO Date:</b> %{{x}}<br><b>{qty_metric}:</b> %{{y:,.0f}}<extra></extra>"
                    ))

            fig_po.update_layout(
                barmode="stack",
                title=f"{qty_metric} Placed on Each PO / Order Date (Stacked by SKU)",
                xaxis_title="PO / Order Date",
                yaxis_title=qty_metric,
                xaxis=dict(type="category")
            )
            fig_po = style_plotly_fig(fig_po, height=680)
            st.plotly_chart(fig_po, use_container_width=True)

            st.markdown(f"**Payment Due Schedule ({qty_metric} Stacked by Customer Name)**")
            fig_due = build_customer_due_chart(filtered_orders, qty_metric)
            st.plotly_chart(fig_due, use_container_width=True)
        else:
            fig_due = build_customer_due_chart(filtered_orders, qty_metric)
            st.plotly_chart(fig_due, use_container_width=True)

        with st.expander("View PO Date vs. Payment Due Date Schedule Table"):
            sched_df = filtered_orders[[
                "Section", "Order Date", "Due Date", "PO / Order Ref", "SO Number",
                "Party Name", "Item Name", "Ordered Qty", "Dispatched Qty", "Pending Qty", "Status"
            ]].sort_values(by=["Due Date", "Order Date", "Item Name"]).copy()
            sched_df["Order Date"] = sched_df["Order Date"].dt.strftime("%Y-%m-%d").fillna("-")
            sched_df["Due Date"] = sched_df["Due Date"].dt.strftime("%Y-%m-%d").fillna("-")
            st.dataframe(sched_df, use_container_width=True, hide_index=True)

        st.divider()

        # ------------------------------------------------
        # Existing Fulfillment & Lead Time Visualizations
        # ------------------------------------------------
        col_chart1, col_chart2 = st.columns(2)

        status_color_map = {
            "Completed": "#00cc96",
            "Partially Delivered": "#ffa502",
            "Unfulfilled (Pending)": "#ff6b6b",
            "Pre-Closed / Cancelled": "#8c9eff"
        }

        with col_chart1:
            st.markdown("**Order Status Breakdown**")
            status_counts = filtered_orders["Status"].value_counts().reset_index()
            status_counts.columns = ["Status", "Count"]
            fig_status = go.Figure(data=[
                go.Bar(
                    x=status_counts["Status"],
                    y=status_counts["Count"],
                    marker_color=[status_color_map.get(s, "#3399ff") for s in status_counts["Status"]],
                    text=status_counts["Count"],
                    textposition="auto"
                )
            ])
            fig_status.update_layout(title="Order Lines by Fulfillment Status", xaxis_title="Status", yaxis_title="Order Lines")
            fig_status = style_plotly_fig(fig_status)
            st.plotly_chart(fig_status, use_container_width=True)

        with col_chart2:
            st.markdown("**Dispatch Lead Time Distribution (Days from Order)**")
            if not filtered_dispatches.empty:
                fig_lt = go.Figure(data=[
                    go.Histogram(
                        x=filtered_dispatches["Days from Order to Dispatch"],
                        nbinsx=20,
                        marker_color="rgba(173, 216, 230, 0.8)",
                        marker_line=dict(color="#3399ff", width=2),
                        name="Dispatch Tranches"
                    )
                ])
                fig_lt.update_layout(title="Days Taken for Consignment Dispatches", xaxis_title="Days from Order Date", yaxis_title="Number of Dispatches")
                fig_lt = style_plotly_fig(fig_lt)
                st.plotly_chart(fig_lt, use_container_width=True)
            else:
                st.info("No partial or complete dispatches recorded in the filtered selection to plot lead times.")

        st.divider()

        # ------------------------------------------------
        # Tabbed Analytical Tables
        # ------------------------------------------------
        tab_all, tab_partial, tab_tranches, tab_parties = st.tabs([
            "📋 All Order Lines & Duration",
            "🚚 Partial & Completed Consignment Tracker",
            "🧾 Dispatch Tranche Log (Invoices)",
            "🏢 Customer / Party Account Summary"
        ])

        with tab_all:
            st.markdown("Complete view of all extracted Sales Order lines (Outstanding + Cleared), fulfillment percentages, and delivery durations.")
            display_orders = filtered_orders.drop(columns=["Line_ID"]).copy()
            for dcol in ["Order Date", "Due Date", "First Dispatch Date", "Latest Dispatch Date"]:
                display_orders[dcol] = display_orders[dcol].dt.strftime("%Y-%m-%d").fillna("-")
            st.dataframe(display_orders, use_container_width=True, hide_index=True)

        with tab_partial:
            st.markdown("Orders that have received at least one dispatch, showing elapsed days from Order Date to 1st Dispatch and Latest/Complete Dispatch.")
            partial_df = filtered_orders[filtered_orders["Dispatch Count"] > 0].copy()
            if not partial_df.empty:
                for dcol in ["Order Date", "Due Date", "First Dispatch Date", "Latest Dispatch Date"]:
                    partial_df[dcol] = partial_df[dcol].dt.strftime("%Y-%m-%d").fillna("-")
                cols_partial = [
                    "Section", "SO Number", "PO / Order Ref", "Party Name", "Item Name",
                    "Ordered Qty", "Dispatched Qty", "Pending Qty", "Fill %",
                    "Order Date", "First Dispatch Date", "Days to 1st Partial Delivery",
                    "Latest Dispatch Date", "Days to Latest Dispatch", "Days to Complete Delivery", "Status"
                ]
                st.dataframe(partial_df[cols_partial], use_container_width=True, hide_index=True)
            else:
                st.info("No orders with partial or complete dispatches found.")

        with tab_tranches:
            st.markdown("Granular breakdown of every GST Sales dispatch tranche against its parent Sales Order.")
            if not filtered_dispatches.empty:
                disp_show = filtered_dispatches.drop(columns=["Line_ID"]).copy()
                for dcol in ["Order Date", "Due Date", "Dispatch Date"]:
                    disp_show[dcol] = disp_show[dcol].dt.strftime("%Y-%m-%d").fillna("-")
                st.dataframe(disp_show, use_container_width=True, hide_index=True)
            else:
                st.info("No dispatch tranches available for the selected filters.")

        with tab_parties:
            st.markdown("Aggregated performance across Customer Accounts.")
            party_summary = filtered_orders.groupby("Party Name", as_index=False).agg(
                Total_Orders=("SO Number", "count"),
                Total_Ordered_Qty=("Ordered Qty", "sum"),
                Total_Dispatched_Qty=("Dispatched Qty", "sum"),
                Total_Pending_Qty=("Pending Qty", "sum"),
                Avg_Days_to_1st_Partial=("Days to 1st Partial Delivery", "mean"),
                Avg_Days_to_Latest_Dispatch=("Days to Latest Dispatch", "mean"),
                Avg_Days_to_Complete=("Days to Complete Delivery", "mean")
            ).sort_values(by="Total_Ordered_Qty", ascending=False)
            party_summary["Fill Rate %"] = np.where(
                party_summary["Total_Ordered_Qty"] > 0,
                np.round(party_summary["Total_Dispatched_Qty"] / party_summary["Total_Ordered_Qty"] * 100, 1),
                0.0
            )
            party_summary["Avg_Days_to_1st_Partial"] = party_summary["Avg_Days_to_1st_Partial"].round(1)
            party_summary["Avg_Days_to_Latest_Dispatch"] = party_summary["Avg_Days_to_Latest_Dispatch"].round(1)
            party_summary["Avg_Days_to_Complete"] = party_summary["Avg_Days_to_Complete"].round(1)
            st.dataframe(party_summary, use_container_width=True, hide_index=True)

        # ------------------------------------------------
        # Excel Export of Cleaned Diagnostics
        # ------------------------------------------------
        st.divider()
        out_buffer = io.BytesIO()
        with pd.ExcelWriter(out_buffer, engine="openpyxl") as writer:
            sku_summary.to_excel(writer, index=False, sheet_name="Order_Book_by_SKU")
            df_orders.drop(columns=["Line_ID"]).to_excel(writer, index=False, sheet_name="Order_Level_Summary")
            if not df_dispatches.empty:
                df_dispatches.drop(columns=["Line_ID"]).to_excel(writer, index=False, sheet_name="Dispatch_Tranches")
            if not df_aging.empty and active_buckets:
                pivot_aging.to_excel(writer, index=False, sheet_name="Daily_Pending_Aging")

        st.download_button(
            label="📥 Download Parsed Order & Lead Time Report (.xlsx)",
            data=out_buffer.getvalue(),
            file_name="parsed_sales_order_lead_times.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

    except Exception as e:
        st.error(f"Error parsing Sales Order Book: {e}")
