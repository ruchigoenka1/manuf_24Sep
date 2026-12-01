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
# Tally Sales Order Book Parser (Outstanding + Cleared)
# ------------------------------------------------
def parse_sales_order_book(uploaded_file):
    if uploaded_file.name.endswith('.csv'):
        raw_df = pd.read_csv(uploaded_file, header=None)
    else:
        raw_df = pd.read_excel(uploaded_file, header=None)

    header_idx = None
    is_compact_format = False
    value_col_idx = None

    for idx, row in raw_df.iterrows():
        c0 = str(row[0]).strip() if pd.notna(row[0]) else ""
        c1 = str(row[1]).strip() if pd.notna(row[1]) else ""
        c2 = str(row[2]).strip() if pd.notna(row[2]) else ""
        if c0 == "Date" and (c1 == "Order Number" or (c1 == "Order" and c2 == "Party's Name")):
            header_idx = idx
            is_compact_format = (c2 == "Party's Name")
            for c_i in range(len(row)):
                cell_txt = str(row[c_i]).strip().lower() if pd.notna(row[c_i]) else ""
                if any(k in cell_txt for k in ["value", "amount", "total"]):
                    value_col_idx = c_i
            break

    if header_idx is None:
        raise ValueError("Could not locate standard 'Date' and 'Order Number' headers in the uploaded sheet.")

    records = []
    current_order = None
    current_section = "Sales Orders Outstanding"

    for idx in range(header_idx + 1, len(raw_df)):
        row = raw_df.iloc[idx]
        col0 = row[0]
        col1 = str(row[1]).strip() if pd.notna(row[1]) else ""

        if pd.isna(col0) and (col1 == "" or col1 == "Number"):
            continue

        if isinstance(col0, str):
            s0 = col0.strip()
            if "Sales Orders Outstanding" in s0:
                if current_order is not None:
                    records.append(current_order)
                    current_order = None
                current_section = "Sales Orders Outstanding"
                continue
            if "Sales Orders Cleared" in s0:
                if current_order is not None:
                    records.append(current_order)
                    current_order = None
                current_section = "Sales Orders Cleared"
                continue
            if s0 in ["Date", "Grand Total"] or ("to" in s0 and len(s0) <= 30 and pd.isna(row[1])):
                continue

        if not is_compact_format:
            # 9-column Tally export format
            col2 = row[2]
            col3 = str(row[3]).strip() if pd.notna(row[3]) else ""
            col4 = row[4]
            col5 = row[5]
            col6 = row[6]
            col7 = row[7]
            col8 = str(row[8]).strip() if pd.notna(row[8]) else ""

            if pd.notna(col5) and (pd.notna(col6) or current_section == "Sales Orders Cleared"):
                if current_order is not None:
                    records.append(current_order)

                order_date = pd.to_datetime(col0, errors='coerce')
                payment_due_date = pd.to_datetime(col7, errors='coerce') if pd.notna(col7) else pd.NaT
                overdue_match = re.search(r'(\d+)', col8)
                overdue_days = int(overdue_match.group(1)) if overdue_match else 0
                pending_qty = 0.0 if current_section == "Sales Orders Cleared" else float(col6)
                order_val = (
                    float(row[value_col_idx])
                    if (value_col_idx is not None and pd.notna(row[value_col_idx]) and isinstance(row[value_col_idx], (int, float, np.number)))
                    else np.nan
                )

                current_order = {
                    "Line_ID": len(records) + 1,
                    "Report Section": current_section,
                    "Order Date": order_date,
                    "PO / Order Ref": col1,
                    "SO Number": "",
                    "Party Name": col3,
                    "Item Name": str(col4).strip(),
                    "Ordered Qty": float(col5),
                    "Pending Qty": pending_qty,
                    "Order Value": order_val,
                    "Payment Due Date": payment_due_date,
                    "Report Overdue Days": overdue_days,
                    "Dispatches": []
                }
            elif current_order is not None:
                sub_date = pd.to_datetime(col0, errors='coerce') if pd.notna(col0) else pd.NaT
                if "Sales Order" in col1:
                    current_order["SO Number"] = col3
                elif col1 == "GST Sales":
                    disp_date = pd.to_datetime(col2, errors='coerce') if pd.notna(col2) else sub_date
                    qty = abs(float(col4)) if pd.notna(col4) else 0.0
                    current_order["Dispatches"].append({
                        "date": disp_date,
                        "qty": qty,
                        "invoice": col3
                    })
        else:
            # 7-column Tally export format (Sales Orders Outstanding + Sales Orders Cleared)
            col2 = str(row[2]).strip() if pd.notna(row[2]) else ""
            col3 = row[3]
            col4 = row[4]
            col5 = row[5]
            col6 = row[6]

            is_sub_voucher = ("Sales Order" in col1) or (col1 in ["Delivery Note", "GST Sales"])
            is_ordered_num = isinstance(col4, (int, float, np.number)) and pd.notna(col4)
            is_master_row = (not is_sub_voucher) and (
                is_ordered_num or (col1 != "" and col2 != "" and pd.notna(col3) and not isinstance(col3, (int, float, np.number)))
            )

            if is_master_row:
                if current_order is not None:
                    records.append(current_order)

                order_date = pd.to_datetime(col0, errors='coerce')
                ordered_qty = float(col4) if is_ordered_num else np.nan
                if current_section == "Sales Orders Cleared":
                    pending_qty = 0.0
                else:
                    pending_qty = float(col5) if (isinstance(col5, (int, float, np.number)) and pd.notna(col5)) else 0.0

                payment_due_date = pd.to_datetime(col6, errors='coerce') if pd.notna(col6) else pd.NaT
                order_val = (
                    float(row[value_col_idx])
                    if (value_col_idx is not None and pd.notna(row[value_col_idx]) and isinstance(row[value_col_idx], (int, float, np.number)))
                    else np.nan
                )

                current_order = {
                    "Line_ID": len(records) + 1,
                    "Report Section": current_section,
                    "Order Date": order_date,
                    "PO / Order Ref": col1,
                    "SO Number": "",
                    "Party Name": col2 if col2 else "Unknown Party",
                    "Item Name": str(col3).strip() if pd.notna(col3) else "Unknown Item",
                    "Ordered Qty": ordered_qty,
                    "Pending Qty": pending_qty,
                    "Order Value": order_val,
                    "Payment Due Date": payment_due_date,
                    "Report Overdue Days": 0,
                    "Dispatches": []
                }
            elif not is_sub_voucher and col1 != "" and col2 == "" and pd.isna(col3) and pd.isna(col4):
                if current_order is not None:
                    records.append(current_order)
                order_date = pd.to_datetime(col0, errors='coerce')
                current_order = {
                    "Line_ID": len(records) + 1,
                    "Report Section": current_section,
                    "Order Date": order_date,
                    "PO / Order Ref": col1,
                    "SO Number": "",
                    "Party Name": "Unspecified Party",
                    "Item Name": "Unspecified Item",
                    "Ordered Qty": np.nan,
                    "Pending Qty": 0.0 if current_section == "Sales Orders Cleared" else (float(col5) if pd.notna(col5) else 0.0),
                    "Order Value": np.nan,
                    "Payment Due Date": pd.to_datetime(col6, errors='coerce') if pd.notna(col6) else pd.NaT,
                    "Report Overdue Days": 0,
                    "Dispatches": []
                }
            elif current_order is not None:
                sub_date = pd.to_datetime(col0, errors='coerce') if pd.notna(col0) else pd.NaT
                if "Sales Order" in col1:
                    current_order["SO Number"] = col2
                elif col1 == "GST Sales":
                    qty = abs(float(col3)) if (isinstance(col3, (int, float, np.number)) and pd.notna(col3)) else 0.0
                    current_order["Dispatches"].append({
                        "date": sub_date,
                        "qty": qty,
                        "invoice": col2
                    })

    if current_order is not None:
        records.append(current_order)

    # Flatten into Order-Level & Dispatch-Level DataFrames
    order_rows = []
    dispatch_rows = []

    for r in records:
        dispatches = sorted(r["Dispatches"], key=lambda x: x["date"]) if r["Dispatches"] else []
        dispatched_qty = sum(d["qty"] for d in dispatches)
        ordered_qty = r["Ordered Qty"] if pd.notna(r["Ordered Qty"]) else (dispatched_qty + r["Pending Qty"])
        fill_pct = (dispatched_qty / ordered_qty * 100) if ordered_qty > 0 else 0.0

        first_disp_date = dispatches[0]["date"] if dispatches else pd.NaT
        last_disp_date = dispatches[-1]["date"] if dispatches else pd.NaT

        days_to_first_partial = (first_disp_date - r["Order Date"]).days if pd.notna(first_disp_date) and pd.notna(r["Order Date"]) else np.nan
        days_to_latest_dispatch = (last_disp_date - r["Order Date"]).days if pd.notna(last_disp_date) and pd.notna(r["Order Date"]) else np.nan

        if r["Pending Qty"] == 0 and dispatched_qty > 0:
            status = "Completed"
            days_to_complete = days_to_latest_dispatch
        elif r["Pending Qty"] == 0 and dispatched_qty == 0:
            status = "Short-Closed / Cancelled"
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
            "Line_ID": r["Line_ID"],
            "Report Section": r["Report Section"],
            "Order Date": r["Order Date"],
            "SO Number": r["SO Number"] if r["SO Number"] else r["PO / Order Ref"],
            "PO / Order Ref": r["PO / Order Ref"],
            "Party Name": r["Party Name"],
            "Account Tag": account_tag,
            "Item Name": r["Item Name"],
            "Ordered Qty": ordered_qty,
            "Dispatched Qty": dispatched_qty,
            "Pending Qty": r["Pending Qty"],
            "Order Value": r["Order Value"],
            "Fill %": round(fill_pct, 1),
            "Status": status,
            "Dispatch Count": len(dispatches),
            "Payment Due Date": r["Payment Due Date"],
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
                "Line_ID": r["Line_ID"],
                "Report Section": r["Report Section"],
                "SO Number": r["SO Number"] if r["SO Number"] else r["PO / Order Ref"],
                "PO / Order Ref": r["PO / Order Ref"],
                "Party Name": r["Party Name"],
                "Item Name": r["Item Name"],
                "Order Date": r["Order Date"],
                "Payment Due Date": r["Payment Due Date"],
                "Tranche #": idx_d,
                "Invoice Ref": d["invoice"],
                "Dispatch Date": d["date"],
                "Dispatched Qty": d["qty"],
                "Cumulative Dispatched": cum_qty,
                "Ordered Qty": ordered_qty,
                "Cumulative Fill %": round((cum_qty / ordered_qty * 100), 1) if ordered_qty > 0 else 0.0,
                "Days from Order to Dispatch": tranche_days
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
    valid_orders = df_orders.dropna(subset=["Order Date"]).copy()
    if valid_orders.empty:
        return pd.DataFrame(), []

    start_date = valid_orders["Order Date"].min()
    inferred_as_of = (valid_orders["Payment Due Date"] + pd.to_timedelta(valid_orders["Report Overdue Days"], unit="D")).max()
    candidate_ends = [valid_orders["Order Date"].max(), valid_orders["Payment Due Date"].max(), inferred_as_of]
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

    order_tuples = list(zip(
        valid_orders["Line_ID"].values,
        valid_orders["Order Date"].values,
        valid_orders["Ordered Qty"].values,
        valid_orders["Status"].values
    ))

    daily_records = []
    for current_day in all_dates:
        cur_np = np.datetime64(current_day)
        bucket_totals = {lbl: 0.0 for lbl in bucket_labels}
        for line_id, o_date, ord_qty, status in order_tuples:
            if status == "Short-Closed / Cancelled":
                continue
            if o_date <= cur_np:
                dispatched_so_far = 0.0
                if line_id in disp_by_line:
                    for d_date, d_qty in disp_by_line[line_id]:
                        if d_date <= cur_np:
                            dispatched_so_far += d_qty
                pending_on_day = max(0.0, ord_qty - dispatched_so_far)
                if pending_on_day > 0:
                    age_days = int((cur_np - o_date) / np.timedelta64(1, 'D'))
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
st.write("Upload a Tally Sales Order export (with `Sales Orders Outstanding` and/or `Sales Orders Cleared`) to track pending backlogs, completed order cycle times, SKU & customer concentration, demand patterns, and pending order aging.")

uploaded_file = st.file_uploader("Upload Sales Order Book (Excel or CSV)", type=["xlsx", "xls", "csv"])

if uploaded_file is not None:
    try:
        df_orders, df_dispatches = parse_sales_order_book(uploaded_file)

        if df_orders.empty:
            st.warning("No order records were extracted from the file.")
            st.stop()

        # ------------------------------------------------
        # Sidebar Filters & Target Dispatch SLA Input
        # ------------------------------------------------
        st.sidebar.header("Dispatch SLA & Global Filters")

        target_dispatch_days = st.sidebar.number_input(
            "Target Dispatch Days (SLA from Order Date)",
            min_value=0,
            max_value=180,
            value=7,
            step=1,
            help="Orders completely dispatched within this many days from Order Date are counted as On-Time."
        )

        # Compute Target Dispatch Date, Threshold Delayed Qty & SLA Status dynamically
        thresh_int = int(target_dispatch_days)
        df_orders["Target Dispatch Date"] = df_orders["Order Date"] + pd.to_timedelta(thresh_int, unit="D")
        df_orders["Dispatch SLA Status"] = np.where(
            df_orders["Status"] == "Completed",
            np.where(df_orders["Days to Complete Delivery"] <= thresh_int, "On-Time", "Late"),
            np.where(
                df_orders["Status"] == "Short-Closed / Cancelled",
                "-",
                np.where(df_orders["Days to Latest Dispatch"] > thresh_int, "Overdue SLA", "Open Within SLA")
            )
        )

        if not df_dispatches.empty:
            df_dispatches["Target Dispatch Date"] = df_dispatches["Order Date"] + pd.to_timedelta(thresh_int, unit="D")
            df_dispatches["On-Time vs Target SLA"] = np.where(
                df_dispatches["Days from Order to Dispatch"] <= thresh_int,
                "On-Time",
                "Late"
            )
            late_disp_by_line = (
                df_dispatches[df_dispatches["Days from Order to Dispatch"] > thresh_int]
                .groupby("Line_ID")["Dispatched Qty"]
                .sum()
            )
            ontime_disp_by_line = (
                df_dispatches[df_dispatches["Days from Order to Dispatch"] <= thresh_int]
                .groupby("Line_ID")["Dispatched Qty"]
                .sum()
            )
            df_orders["Late Dispatched Qty"] = df_orders["Line_ID"].map(late_disp_by_line).fillna(0.0)
            df_orders["On-Time Dispatched Qty"] = df_orders["Line_ID"].map(ontime_disp_by_line).fillna(0.0)
        else:
            df_orders["Late Dispatched Qty"] = 0.0
            df_orders["On-Time Dispatched Qty"] = 0.0

        df_orders["Dispatched after threshold days"] = np.where(
            df_orders["Late Dispatched Qty"] > 0,
            "Yes",
            "No"
        )

        st.sidebar.divider()

        sections = ["All Sections"] + sorted(df_orders["Report Section"].unique().tolist())
        selected_section = st.sidebar.selectbox("Report Section", sections)

        parties = ["All Parties"] + sorted(df_orders["Party Name"].unique().tolist())
        selected_party = st.sidebar.selectbox("Party Name (Customer / PA / PLA)", parties)

        statuses = ["All Statuses"] + sorted(df_orders["Status"].unique().tolist())
        selected_status = st.sidebar.selectbox("Fulfillment Status", statuses)

        items = ["All Items"] + sorted(df_orders["Item Name"].unique().tolist())
        selected_item = st.sidebar.selectbox("Item / SKU", items)

        # Apply Global Filters
        filtered_orders = df_orders.copy()
        if selected_section != "All Sections":
            filtered_orders = filtered_orders[filtered_orders["Report Section"] == selected_section]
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

        has_value_col = ("Order Value" in filtered_orders.columns) and filtered_orders["Order Value"].notna().any()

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

        avg_days_first_partial = filtered_orders["Days to 1st Partial Delivery"].mean()
        avg_days_latest_disp = filtered_orders["Days to Latest Dispatch"].mean()
        avg_days_complete = filtered_orders["Days to Complete Delivery"].mean()

        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("Total Order Lines", f"{total_order_lines:,}")
        k2.metric("Unit Fill Rate", f"{round(overall_unit_fill, 1)}%", f"{int(total_dispatched_units):,} / {int(total_ordered_units):,} units")
        k3.metric("Avg Days to 1st Partial", f"{round(avg_days_first_partial, 1)} d" if pd.notna(avg_days_first_partial) else "N/A")
        k4.metric("Avg Days to Latest Dispatch", f"{round(avg_days_latest_disp, 1)} d" if pd.notna(avg_days_latest_disp) else "N/A")
        k5.metric("Avg Days to Complete", f"{round(avg_days_complete, 1)} d" if pd.notna(avg_days_complete) else "0 Completed")

        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Completed Orders (Cleared)", f"{completed_count:,}")
        s2.metric("Partially Delivered Orders", f"{partial_count:,}")
        s3.metric("Unfulfilled (0% Dispatched)", f"{unfulfilled_count:,}")
        s4.metric("Distinct SKUs in Book", f"{filtered_orders['Item Name'].nunique():,}")

        st.divider()

        # ------------------------------------------------
        # Section: Sales Orders Cleared (Completed Orders)
        # ------------------------------------------------
        st.subheader("✅ Sales Orders Cleared (Completed Orders)")

        base_cleared_orders = filtered_orders[
            (filtered_orders["Report Section"] == "Sales Orders Cleared") | (filtered_orders["Status"] == "Completed")
        ].copy()

        col_cl_ctrl1, col_cl_ctrl2, col_cl_ctrl3 = st.columns([1.0, 1.5, 1.5])
        with col_cl_ctrl1:
            inline_target = st.number_input(
                "Target Dispatch Window (Days)",
                min_value=0,
                max_value=180,
                value=int(target_dispatch_days),
                step=1,
                key="inline_target_dispatch_days"
            )
            if inline_target != int(target_dispatch_days):
                target_dispatch_days = inline_target
                thresh_int = int(target_dispatch_days)
                filtered_orders["Target Dispatch Date"] = filtered_orders["Order Date"] + pd.to_timedelta(thresh_int, unit="D")
                filtered_orders["Dispatch SLA Status"] = np.where(
                    filtered_orders["Status"] == "Completed",
                    np.where(filtered_orders["Days to Complete Delivery"] <= thresh_int, "On-Time", "Late"),
                    np.where(filtered_orders["Status"] == "Short-Closed / Cancelled", "-", "Pending")
                )
                if not filtered_dispatches.empty:
                    filtered_dispatches["Target Dispatch Date"] = filtered_dispatches["Order Date"] + pd.to_timedelta(thresh_int, unit="D")
                    filtered_dispatches["On-Time vs Target SLA"] = np.where(
                        filtered_dispatches["Days from Order to Dispatch"] <= thresh_int,
                        "On-Time",
                        "Late"
                    )
                    late_map = (
                        filtered_dispatches[filtered_dispatches["Days from Order to Dispatch"] > thresh_int]
                        .groupby("Line_ID")["Dispatched Qty"]
                        .sum()
                    )
                    ontime_map = (
                        filtered_dispatches[filtered_dispatches["Days from Order to Dispatch"] <= thresh_int]
                        .groupby("Line_ID")["Dispatched Qty"]
                        .sum()
                    )
                    filtered_orders["Late Dispatched Qty"] = filtered_orders["Line_ID"].map(late_map).fillna(0.0)
                    filtered_orders["On-Time Dispatched Qty"] = filtered_orders["Line_ID"].map(ontime_map).fillna(0.0)
                    filtered_orders["Dispatched after threshold days"] = np.where(
                        filtered_orders["Late Dispatched Qty"] > 0, "Yes", "No"
                    )
                base_cleared_orders["Target Dispatch Date"] = base_cleared_orders["Order Date"] + pd.to_timedelta(thresh_int, unit="D")
                base_cleared_orders["Dispatch SLA Status"] = np.where(
                    base_cleared_orders["Status"] == "Completed",
                    np.where(base_cleared_orders["Days to Complete Delivery"] <= thresh_int, "On-Time", "Late"),
                    np.where(base_cleared_orders["Status"] == "Short-Closed / Cancelled", "-", "Pending")
                )

        with col_cl_ctrl2:
            cleared_parties = ["All Parties"] + sorted(base_cleared_orders["Party Name"].unique().tolist())
            selected_cleared_party = st.selectbox(
                "Filter Cleared Orders by Party",
                cleared_parties,
                key="cleared_section_party_filter"
            )

        with col_cl_ctrl3:
            sku_pool_for_cleared = (
                base_cleared_orders[base_cleared_orders["Party Name"] == selected_cleared_party]
                if selected_cleared_party != "All Parties"
                else base_cleared_orders
            )
            cleared_skus = ["All SKUs"] + sorted(sku_pool_for_cleared["Item Name"].unique().tolist())
            selected_cleared_sku = st.selectbox(
                "Filter Cleared Orders by SKU",
                cleared_skus,
                key="cleared_section_sku_filter"
            )

        cleared_orders = base_cleared_orders.copy()
        if selected_cleared_party != "All Parties":
            cleared_orders = cleared_orders[cleared_orders["Party Name"] == selected_cleared_party]
        if selected_cleared_sku != "All SKUs":
            cleared_orders = cleared_orders[cleared_orders["Item Name"] == selected_cleared_sku]

        if not cleared_orders.empty:
            completed_only = cleared_orders[cleared_orders["Status"] == "Completed"].copy()
            short_closed_count = (cleared_orders["Status"] == "Short-Closed / Cancelled").sum()
            cleared_units = completed_only["Dispatched Qty"].sum()
            avg_cleared_cycle = completed_only["Days to Complete Delivery"].mean()
            median_days_complete = completed_only["Days to Complete Delivery"].median()

            valid_sla_orders = completed_only.dropna(subset=["Days to Complete Delivery"]).copy()
            on_time_lines = (valid_sla_orders["Days to Complete Delivery"] <= int(target_dispatch_days)).sum()
            total_eval_lines = len(valid_sla_orders)
            on_time_pct = (on_time_lines / total_eval_lines * 100) if total_eval_lines > 0 else np.nan

            c1, c2, c3, c4, c5 = st.columns(5)
            c1.metric("Cleared Order Lines", f"{len(completed_only):,}", f"{short_closed_count} short-closed" if short_closed_count > 0 else "100% fulfilled")
            c2.metric("Cleared Units Dispatched", f"{int(cleared_units):,}")
            c3.metric("Avg Cycle Time (Order → Clear)", f"{round(avg_cleared_cycle, 1)} d" if pd.notna(avg_cleared_cycle) else "N/A")
            c4.metric("Median Cycle Time", f"{round(median_days_complete, 1)} d" if pd.notna(median_days_complete) else "N/A")
            c5.metric(
                f"On-Time Clearance (≤ {int(target_dispatch_days)}d)",
                f"{round(on_time_pct, 1)}%" if pd.notna(on_time_pct) else "N/A",
                f"{on_time_lines:,} / {total_eval_lines:,} lines" if total_eval_lines > 0 else None
            )

            # Row 1: Order-to-Clearance Cycle Time Distribution
            if not valid_sla_orders.empty:
                fig_ct = go.Figure(data=[
                    go.Histogram(
                        x=valid_sla_orders["Days to Complete Delivery"],
                        nbinsx=20,
                        marker_color="rgba(0, 204, 150, 0.8)",
                        marker_line=dict(color="#00cc96", width=1.5),
                        name="Cleared Orders"
                    )
                ])
                fig_ct.add_vline(
                    x=int(target_dispatch_days),
                    line_width=2,
                    line_dash="dash",
                    line_color="#ff9f1c",
                    annotation_text=f"Target: {int(target_dispatch_days)}d",
                    annotation_position="top right",
                    annotation_font_color="#ff9f1c"
                )
                fig_ct = style_plotly_fig(fig_ct, height=440)
                fig_ct.update_layout(
                    title=f"Order-to-Clearance Cycle Time vs. {int(target_dispatch_days)}-Day Target",
                    xaxis_title="Days from Order Date to Final Clearance",
                    yaxis_title="Number of Cleared Order Lines",
                    margin=dict(l=20, r=20, t=70, b=60)
                )
                st.plotly_chart(fig_ct, use_container_width=True)

            # Row 2: Cleared Units Completed by Final Dispatch Date
            valid_cd = completed_only.dropna(subset=["Latest Dispatch Date"]).copy()
            if not valid_cd.empty:
                valid_cd["Clear_Date_Str"] = valid_cd["Latest Dispatch Date"].dt.strftime("%Y-%m-%d")
                valid_cd["SLA_Bucket"] = np.where(
                    valid_cd["Days to Complete Delivery"] <= int(target_dispatch_days),
                    f"On-Time (≤ {int(target_dispatch_days)}d)",
                    f"Late (> {int(target_dispatch_days)}d)"
                )
                daily_cleared = (
                    valid_cd.groupby(["Clear_Date_Str", "SLA_Bucket"], as_index=False)
                    .agg(Cleared_Units=("Dispatched Qty", "sum"))
                    .sort_values("Clear_Date_Str")
                )
                fig_cd = go.Figure()
                for bucket_name, b_color in [
                    (f"On-Time (≤ {int(target_dispatch_days)}d)", "#00cc96"),
                    (f"Late (> {int(target_dispatch_days)}d)", "#ff595e")
                ]:
                    sub_cd = daily_cleared[daily_cleared["SLA_Bucket"] == bucket_name]
                    if not sub_cd.empty:
                        fig_cd.add_trace(go.Bar(
                            x=sub_cd["Clear_Date_Str"],
                            y=sub_cd["Cleared_Units"],
                            name=bucket_name,
                            marker_color=b_color,
                            hovertemplate=f"<b>Clearance Date:</b> %{{x}}<br><b>Status:</b> {bucket_name}<br><b>Cleared Units:</b> %{{y:,.0f}}<extra></extra>"
                        ))
                fig_cd = style_plotly_fig(fig_cd, height=480)
                fig_cd.update_layout(
                    barmode="stack",
                    title="Cleared Units Completed by Final Dispatch Date (On-Time vs. Late)",
                    xaxis_title="Final Clearance Date",
                    yaxis_title="Cleared Units",
                    xaxis=dict(
                        type="category",
                        categoryorder="category ascending",
                        tickangle=-45,
                        automargin=True
                    ),
                    legend=dict(
                        orientation="h",
                        yanchor="bottom",
                        y=1.02,
                        xanchor="right",
                        x=1.0
                    ),
                    margin=dict(l=20, r=20, t=80, b=90)
                )
                st.plotly_chart(fig_cd, use_container_width=True)

            # Row 3: Candle / Box-Whisker Graph of Clearance Days by SKU
            st.markdown("#### 🕯️ Clearance Days Distribution by SKU (Min / Q1 / Median / Q3 / Max)")
            if not valid_sla_orders.empty:
                sku_candle_stats = (
                    valid_sla_orders.groupby("Item Name", as_index=False)
                    .agg(
                        Order_Count=("Days to Complete Delivery", "count"),
                        Median_Days=("Days to Complete Delivery", "median"),
                        Mean_Days=("Days to Complete Delivery", "mean"),
                        Min_Days=("Days to Complete Delivery", "min"),
                        Max_Days=("Days to Complete Delivery", "max")
                    )
                )

                col_cdl1, col_cdl2 = st.columns([1.2, 1.8])
                with col_cdl1:
                    candle_limit = st.selectbox(
                        "SKUs in Candle Chart",
                        ["Top 25 SKUs", "Top 50 SKUs", "All SKUs"],
                        index=0,
                        key="cleared_candle_sku_limit"
                    )
                with col_cdl2:
                    candle_sort = st.radio(
                        "Sort SKUs By",
                        ["Cleared Order Count", "Median Cycle Days (Slowest First)", "Max Cycle Days (Slowest First)"],
                        horizontal=True,
                        key="cleared_candle_sku_sort"
                    )

                if candle_sort == "Cleared Order Count":
                    sku_candle_stats = sku_candle_stats.sort_values(by=["Order_Count", "Median_Days"], ascending=[False, False])
                elif candle_sort == "Median Cycle Days (Slowest First)":
                    sku_candle_stats = sku_candle_stats.sort_values(by=["Median_Days", "Max_Days"], ascending=[False, False])
                else:
                    sku_candle_stats = sku_candle_stats.sort_values(by=["Max_Days", "Median_Days"], ascending=[False, False])

                if candle_limit == "Top 25 SKUs":
                    candle_sku_order = sku_candle_stats.head(25)["Item Name"].tolist()
                elif candle_limit == "Top 50 SKUs":
                    candle_sku_order = sku_candle_stats.head(50)["Item Name"].tolist()
                else:
                    candle_sku_order = sku_candle_stats["Item Name"].tolist()

                candle_plot_df = valid_sla_orders[valid_sla_orders["Item Name"].isin(candle_sku_order)].copy()

                fig_candle = go.Figure()
                fig_candle.add_trace(go.Box(
                    x=candle_plot_df["Item Name"],
                    y=candle_plot_df["Days to Complete Delivery"],
                    name="Clearance Days",
                    boxpoints="all",
                    jitter=0.3,
                    pointpos=0,
                    marker=dict(color="#3399ff", size=5, opacity=0.7),
                    line=dict(color="#00cc96", width=1.8),
                    fillcolor="rgba(0, 204, 150, 0.25)",
                    boxmean=True
                ))
                fig_candle.add_hline(
                    y=int(target_dispatch_days),
                    line_width=2,
                    line_dash="dash",
                    line_color="#ff9f1c",
                    annotation_text=f"Target SLA: {int(target_dispatch_days)}d",
                    annotation_position="top right",
                    annotation_font_color="#ff9f1c"
                )
                fig_candle = style_plotly_fig(fig_candle, height=580)
                fig_candle.update_layout(
                    title=f"SKU Clearance Cycle Time Candle Chart — Min, Q1, Median, Mean, Q3 & Max ({candle_limit})",
                    xaxis_title="SKU / Item Name",
                    yaxis_title="Days from Order Date to Final Clearance",
                    xaxis=dict(
                        type="category",
                        categoryorder="array",
                        categoryarray=candle_sku_order,
                        tickangle=-45,
                        tickfont=dict(size=10),
                        automargin=True
                    ),
                    showlegend=False,
                    margin=dict(l=20, r=20, t=70, b=150)
                )
                st.plotly_chart(fig_candle, use_container_width=True)

            # ------------------------------------------------
            # Subsection: SKU-Wise & Party-Wise On-Time Clearance
            # ------------------------------------------------
            st.markdown(f"#### 🎯 SKU-Wise & Party-Wise On-Time Clearance (Target ≤ {int(target_dispatch_days)} Days)")

            if not valid_sla_orders.empty:
                valid_sla_orders["Is_On_Time"] = valid_sla_orders["Days to Complete Delivery"] <= int(target_dispatch_days)

                col_ot_ctrl1, col_ot_ctrl2 = st.columns([1.2, 1.8])
                with col_ot_ctrl1:
                    ot_display_limit = st.selectbox(
                        "Items / Parties to Display in Bar Charts",
                        ["Top 25 (by Cleared Volume)", "Top 50 (by Cleared Volume)", "All (Scrollable)"],
                        index=0,
                        key="ot_breakdown_limit"
                    )
                with col_ot_ctrl2:
                    ot_sort_choice = st.radio(
                        "Sort On-Time Bars By",
                        ["On-Time % (Highest First)", "On-Time % (Lowest First — Bottlenecks)", "Total Cleared Orders"],
                        horizontal=True,
                        key="ot_breakdown_sort"
                    )

                def prepare_ot_summary(df_src, group_col):
                    agg_df = df_src.groupby(group_col, as_index=False).agg(
                        Total_Cleared_Orders=("Is_On_Time", "count"),
                        On_Time_Orders=("Is_On_Time", "sum"),
                        Cleared_Units=("Dispatched Qty", "sum"),
                        Avg_Cycle_Days=("Days to Complete Delivery", "mean"),
                        Median_Cycle_Days=("Days to Complete Delivery", "median")
                    )
                    agg_df["Late_Orders"] = agg_df["Total_Cleared_Orders"] - agg_df["On_Time_Orders"]
                    agg_df["On_Time_%"] = np.round(agg_df["On_Time_Orders"] / agg_df["Total_Cleared_Orders"] * 100, 1)
                    agg_df["Avg_Cycle_Days"] = agg_df["Avg_Cycle_Days"].round(1)
                    agg_df["Median_Cycle_Days"] = agg_df["Median_Cycle_Days"].round(1)

                    if ot_display_limit == "Top 25 (by Cleared Volume)":
                        agg_df = agg_df.sort_values(by=["Total_Cleared_Orders", "Cleared_Units"], ascending=[False, False]).head(25)
                    elif ot_display_limit == "Top 50 (by Cleared Volume)":
                        agg_df = agg_df.sort_values(by=["Total_Cleared_Orders", "Cleared_Units"], ascending=[False, False]).head(50)

                    if ot_sort_choice == "On-Time % (Highest First)":
                        agg_df = agg_df.sort_values(by=["On_Time_%", "Total_Cleared_Orders"], ascending=[False, False])
                    elif ot_sort_choice == "On-Time % (Lowest First — Bottlenecks)":
                        agg_df = agg_df.sort_values(by=["On_Time_%", "Total_Cleared_Orders"], ascending=[True, False])
                    else:
                        agg_df = agg_df.sort_values(by=["Total_Cleared_Orders", "On_Time_%"], ascending=[False, False])

                    return agg_df

                # 1. SKU-Wise On-Time Clearance Bar Graph (with Cleared Volume)
                sku_ot_df = prepare_ot_summary(valid_sla_orders, "Item Name")
                fig_sku_ot = go.Figure()
                fig_sku_ot.add_trace(go.Bar(
                    y=sku_ot_df["Item Name"],
                    x=sku_ot_df["On_Time_%"],
                    orientation="h",
                    name=f"On-Time % (≤ {int(target_dispatch_days)}d)",
                    marker_color="#00cc96",
                    text=[
                        f"{pct:.1f}% ({int(ot)}/{int(tot)} | {int(vol):,} units)"
                        for pct, ot, tot, vol in zip(
                            sku_ot_df["On_Time_%"],
                            sku_ot_df["On_Time_Orders"],
                            sku_ot_df["Total_Cleared_Orders"],
                            sku_ot_df["Cleared_Units"]
                        )
                    ],
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate=(
                        "<b>SKU:</b> %{y}<br>"
                        "<b>On-Time Clearance:</b> %{x:.1f}%<br>"
                        "<b>On-Time / Total Orders:</b> %{customdata[0]} / %{customdata[1]}<br>"
                        "<b>Cleared Volume:</b> %{customdata[2]:,.0f} units<br>"
                        "<b>Avg Cycle Days:</b> %{customdata[3]} d<extra></extra>"
                    ),
                    customdata=np.stack([
                        sku_ot_df["On_Time_Orders"],
                        sku_ot_df["Total_Cleared_Orders"],
                        sku_ot_df["Cleared_Units"],
                        sku_ot_df["Avg_Cycle_Days"]
                    ], axis=-1)
                ))
                sku_ot_height = max(420, len(sku_ot_df) * 26 + 130)
                fig_sku_ot = style_plotly_fig(fig_sku_ot, height=sku_ot_height)
                fig_sku_ot.update_layout(
                    title=f"SKU-Wise On-Time Clearance % & Cleared Volume (Target ≤ {int(target_dispatch_days)} Days)",
                    xaxis_title="On-Time Clearance %",
                    yaxis_title="SKU / Item Name",
                    xaxis=dict(range=[0, 132]),
                    yaxis=dict(autorange="reversed", tickfont=dict(size=11)),
                    showlegend=False,
                    margin=dict(l=20, r=40, t=70, b=50)
                )
                if ot_display_limit == "All (Scrollable)" and len(sku_ot_df) > 30:
                    with st.container(height=650):
                        st.plotly_chart(fig_sku_ot, use_container_width=True)
                else:
                    st.plotly_chart(fig_sku_ot, use_container_width=True)

                # 2. Party-Wise On-Time Clearance Bar Graph (with Cleared Volume)
                party_ot_df = prepare_ot_summary(valid_sla_orders, "Party Name")
                fig_party_ot = go.Figure()
                fig_party_ot.add_trace(go.Bar(
                    y=party_ot_df["Party Name"],
                    x=party_ot_df["On_Time_%"],
                    orientation="h",
                    name=f"On-Time % (≤ {int(target_dispatch_days)}d)",
                    marker_color="#3399ff",
                    text=[
                        f"{pct:.1f}% ({int(ot)}/{int(tot)} | {int(vol):,} units)"
                        for pct, ot, tot, vol in zip(
                            party_ot_df["On_Time_%"],
                            party_ot_df["On_Time_Orders"],
                            party_ot_df["Total_Cleared_Orders"],
                            party_ot_df["Cleared_Units"]
                        )
                    ],
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate=(
                        "<b>Party:</b> %{y}<br>"
                        "<b>On-Time Clearance:</b> %{x:.1f}%<br>"
                        "<b>On-Time / Total Orders:</b> %{customdata[0]} / %{customdata[1]}<br>"
                        "<b>Cleared Volume:</b> %{customdata[2]:,.0f} units<br>"
                        "<b>Avg Cycle Days:</b> %{customdata[3]} d<extra></extra>"
                    ),
                    customdata=np.stack([
                        party_ot_df["On_Time_Orders"],
                        party_ot_df["Total_Cleared_Orders"],
                        party_ot_df["Cleared_Units"],
                        party_ot_df["Avg_Cycle_Days"]
                    ], axis=-1)
                ))
                party_ot_height = max(420, len(party_ot_df) * 26 + 130)
                fig_party_ot = style_plotly_fig(fig_party_ot, height=party_ot_height)
                fig_party_ot.update_layout(
                    title=f"Party-Wise On-Time Clearance % & Cleared Volume (Target ≤ {int(target_dispatch_days)} Days)",
                    xaxis_title="On-Time Clearance %",
                    yaxis_title="Party Name",
                    xaxis=dict(range=[0, 132]),
                    yaxis=dict(autorange="reversed", tickfont=dict(size=11)),
                    showlegend=False,
                    margin=dict(l=20, r=40, t=70, b=50)
                )
                if ot_display_limit == "All (Scrollable)" and len(party_ot_df) > 30:
                    with st.container(height=650):
                        st.plotly_chart(fig_party_ot, use_container_width=True)
                else:
                    st.plotly_chart(fig_party_ot, use_container_width=True)

                with st.expander("View SKU-Wise & Party-Wise On-Time Clearance Tables", expanded=False):
                    t_ot_sku, t_ot_party = st.columns(2)
                    with t_ot_sku:
                        st.markdown("**SKU-Wise On-Time Summary**")
                        st.dataframe(sku_ot_df, use_container_width=True, hide_index=True)
                    with t_ot_party:
                        st.markdown("**Party-Wise On-Time Summary**")
                        st.dataframe(party_ot_df, use_container_width=True, hide_index=True)

            with st.expander("View Sales Orders Cleared Register", expanded=False):
                cleared_disp = cleared_orders[[
                    "SO Number", "PO / Order Ref", "Party Name", "Item Name",
                    "Ordered Qty", "Dispatched Qty", "Order Date", "Target Dispatch Date",
                    "First Dispatch Date", "Latest Dispatch Date",
                    "Days to Complete Delivery", "Dispatch Count", "Dispatch SLA Status", "Status"
                ]].sort_values(by=["Latest Dispatch Date", "Order Date"], ascending=[False, False]).copy()
                for dcol in ["Order Date", "Target Dispatch Date", "First Dispatch Date", "Latest Dispatch Date"]:
                    cleared_disp[dcol] = cleared_disp[dcol].dt.strftime("%Y-%m-%d").fillna("-")
                st.dataframe(cleared_disp, use_container_width=True, hide_index=True)
        else:
            st.info("No cleared / completed sales orders found under the current filter selection.")

        st.divider()

        # ------------------------------------------------
        # Section: Top-X Customer Contribution & Concentration Analysis
        # ------------------------------------------------
        st.subheader("🏆 Top Customer Contribution & Concentration Analysis")

        c_top1, c_top2, c_top3, c_top4 = st.columns([1.2, 1.3, 1.1, 1.1])
        with c_top1:
            contrib_metric_choice = st.radio(
                "Contribution Basis",
                ["Quantity (Ordered Units)", "Value (Order Amount)"],
                horizontal=False,
                key="top_cust_metric_basis"
            )
        with c_top2:
            selection_rule = st.radio(
                "Selection Method",
                ["Top X Customers (Count)", "Target Cumulative % Share"],
                horizontal=False,
                key="top_cust_selection_rule"
            )
        with c_top3:
            top_x_input = st.number_input(
                "Top X Customers (e.g., 20)",
                min_value=1,
                max_value=500,
                value=20,
                step=1,
                key="top_x_customers_input"
            )
        with c_top4:
            target_share_pct = st.number_input(
                "Target Cumulative % Share",
                min_value=1.0,
                max_value=100.0,
                value=80.0,
                step=5.0,
                key="top_cust_target_pct_input"
            )

        if contrib_metric_choice == "Value (Order Amount)" and not has_value_col:
            st.info("ℹ️ The uploaded Tally export does not contain a separate Rate / Order Value column—falling back to **Quantity (Ordered Units)**.")
            active_contrib_col = "Ordered Qty"
            active_metric_label = "Ordered Qty (Units)"
        elif contrib_metric_choice == "Value (Order Amount)":
            active_contrib_col = "Order Value"
            active_metric_label = "Order Value"
        else:
            active_contrib_col = "Ordered Qty"
            active_metric_label = "Ordered Qty (Units)"

        cust_contrib = (
            filtered_orders.groupby("Party Name", as_index=False)
            .agg(
                Metric_Total=(active_contrib_col, "sum"),
                Ordered_Units=("Ordered Qty", "sum"),
                Dispatched_Units=("Dispatched Qty", "sum"),
                Pending_Units=("Pending Qty", "sum"),
                Unique_SOs=("SO Number", "nunique"),
                Order_Lines=("Line_ID", "count"),
                Distinct_SKUs=("Item Name", "nunique")
            )
            .sort_values(by=["Metric_Total", "Order_Lines"], ascending=[False, False])
            .reset_index(drop=True)
        )

        grand_total_metric = cust_contrib["Metric_Total"].sum()
        if not cust_contrib.empty and grand_total_metric > 0:
            cust_contrib["Rank"] = np.arange(1, len(cust_contrib) + 1)
            cust_contrib["Share_%"] = cust_contrib["Metric_Total"] / grand_total_metric * 100
            cust_contrib["Cum_Share_%"] = cust_contrib["Share_%"].cumsum()

            if selection_rule == "Top X Customers (Count)":
                n_selected = min(int(top_x_input), len(cust_contrib))
                top_cust_df = cust_contrib.head(n_selected).copy()
            else:
                below_target = cust_contrib[cust_contrib["Cum_Share_%"] < float(target_share_pct)]
                n_selected = min(len(below_target) + 1, len(cust_contrib))
                top_cust_df = cust_contrib.head(n_selected).copy()

            others_df = cust_contrib.iloc[n_selected:].copy()
            top_sum = top_cust_df["Metric_Total"].sum()
            others_sum = others_df["Metric_Total"].sum()
            top_share_achieved = (top_sum / grand_total_metric * 100) if grand_total_metric > 0 else 0.0

            m_c1, m_c2, m_c3, m_c4 = st.columns(4)
            m_c1.metric("Selected Top Customers", f"{len(top_cust_df):,} / {len(cust_contrib):,}")
            m_c2.metric(f"Top {len(top_cust_df)} {active_metric_label}", f"{top_sum:,.0f}")
            m_c3.metric("Combined Contribution %", f"{top_share_achieved:.1f}%")
            m_c4.metric(f"Remaining {len(others_df):,} Customers", f"{others_sum:,.0f} ({100 - top_share_achieved:.1f}%)")

            col_pie, col_bar = st.columns([1.0, 1.4])

            with col_pie:
                if len(top_cust_df) <= 10:
                    pie_labels = top_cust_df["Party Name"].tolist() + ([f"Others ({len(others_df)} Parties)"] if len(others_df) > 0 else [])
                    pie_values = top_cust_df["Metric_Total"].tolist() + ([others_sum] if len(others_df) > 0 else [])
                else:
                    pie_labels = [f"Top {len(top_cust_df)} Customers", f"Remaining {len(others_df)} Customers"]
                    pie_values = [top_sum, others_sum]

                fig_pie = go.Figure(data=[
                    go.Pie(
                        labels=pie_labels,
                        values=pie_values,
                        hole=0.42,
                        textinfo="percent+label",
                        textposition="inside",
                        insidetextorientation="radial",
                        marker=dict(
                            colors=px.colors.qualitative.Set2 + px.colors.qualitative.Plotly,
                            line=dict(color="#0E1117", width=1.5)
                        ),
                        hovertemplate="<b>%{label}</b><br>" + f"{active_metric_label}: " + "%{value:,.0f}<br>Share: %{percent}<extra></extra>"
                    )
                ])
                fig_pie = style_plotly_fig(fig_pie, height=500)
                fig_pie.update_layout(
                    title=f"Contribution Split: Top {len(top_cust_df)} Customers vs. Others",
                    showlegend=False,
                    margin=dict(l=20, r=20, t=70, b=30)
                )
                st.plotly_chart(fig_pie, use_container_width=True)

            with col_bar:
                fig_pareto = go.Figure()
                fig_pareto.add_trace(go.Bar(
                    x=top_cust_df["Party Name"],
                    y=top_cust_df["Metric_Total"],
                    name=active_metric_label,
                    marker_color="#3399ff",
                    text=[f"{s:.1f}%" for s in top_cust_df["Share_%"]],
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate=(
                        "<b>Rank #%{customdata[0]}:</b> %{x}<br>"
                        f"<b>{active_metric_label}:</b> " + "%{y:,.0f}<br>"
                        "<b>Share:</b> %{customdata[1]:.2f}%<br>"
                        "<b>Cumulative Share:</b> %{customdata[2]:.2f}%<extra></extra>"
                    ),
                    customdata=np.stack([
                        top_cust_df["Rank"],
                        top_cust_df["Share_%"],
                        top_cust_df["Cum_Share_%"]
                    ], axis=-1)
                ))
                fig_pareto.add_trace(go.Scatter(
                    x=top_cust_df["Party Name"],
                    y=top_cust_df["Cum_Share_%"],
                    name="Cumulative Share %",
                    yaxis="y2",
                    mode="lines+markers",
                    line=dict(color="#ff9f1c", width=2.5),
                    marker=dict(size=6, color="#ff9f1c")
                ))
                fig_pareto = style_plotly_fig(fig_pareto, height=500)
                fig_pareto.update_layout(
                    title=f"Top {len(top_cust_df)} Customers — Volume & Cumulative Share %",
                    xaxis_title="Customer / Party Name",
                    yaxis=dict(title=active_metric_label, rangemode="tozero", gridcolor="#2b2b2b"),
                    yaxis2=dict(
                        title="Cumulative %",
                        overlaying="y",
                        side="right",
                        range=[0, 108],
                        showgrid=False,
                        color="#ff9f1c"
                    ),
                    xaxis=dict(
                        type="category",
                        categoryorder="array",
                        categoryarray=top_cust_df["Party Name"].tolist(),
                        tickangle=-45,
                        tickfont=dict(size=10),
                        automargin=True
                    ),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
                    margin=dict(l=20, r=40, t=75, b=130)
                )
                st.plotly_chart(fig_pareto, use_container_width=True)

            with st.expander(f"📋 View Top {len(top_cust_df)} Customers Contribution List", expanded=False):
                top_list_disp = top_cust_df[[
                    "Rank", "Party Name", "Ordered_Units", "Dispatched_Units", "Pending_Units",
                    "Share_%", "Cum_Share_%", "Unique_SOs", "Order_Lines", "Distinct_SKUs"
                ]].copy()
                if active_contrib_col == "Order Value":
                    top_list_disp.insert(2, "Order Value", top_cust_df["Metric_Total"].round(2))
                top_list_disp["Share_%"] = top_list_disp["Share_%"].round(2)
                top_list_disp["Cum_Share_%"] = top_list_disp["Cum_Share_%"].round(2)
                st.dataframe(top_list_disp, use_container_width=True, hide_index=True)
        else:
            st.info("No customer order volume available for concentration analysis.")

        st.divider()

        # ------------------------------------------------
        # Section: Party-Wise Demand Pattern & Order Cadence
        # ------------------------------------------------
        st.subheader("📊 Party-Wise Demand Pattern & Order Cadence")

        valid_demand_orders = filtered_orders.dropna(subset=["Order Date"]).copy()
        if not valid_demand_orders.empty:
            min_o_date = valid_demand_orders["Order Date"].min()
            max_o_date = valid_demand_orders["Order Date"].max()
            total_calendar_days = max(1, (max_o_date - min_o_date).days + 1)

            st.markdown(
                f"Analyzes customer ordering frequency, daily peak demand, batch sizes, and demand volatility across the **{total_calendar_days}-day** order window (`{min_o_date.strftime('%Y-%m-%d')}` to `{max_o_date.strftime('%Y-%m-%d')}`)."
            )

            p_base = valid_demand_orders.groupby("Party Name", as_index=False).agg(
                Unique_SOs=("SO Number", "nunique"),
                Order_Lines=("Line_ID", "count"),
                Active_Order_Days=("Order Date", "nunique"),
                Total_Ordered_Qty=("Ordered Qty", "sum"),
                Total_Dispatched_Qty=("Dispatched Qty", "sum"),
                Total_Pending_Qty=("Pending Qty", "sum"),
                Distinct_SKUs=("Item Name", "nunique"),
                First_Order_Date=("Order Date", "min"),
                Last_Order_Date=("Order Date", "max")
            )

            p_daily = valid_demand_orders.groupby(["Party Name", "Order Date"], as_index=False).agg(
                Daily_Qty=("Ordered Qty", "sum"),
                Daily_Lines=("Line_ID", "count"),
                Daily_SOs=("SO Number", "nunique")
            )
            p_daily_stats = p_daily.groupby("Party Name", as_index=False).agg(
                Max_Daily_Qty=("Daily_Qty", "max"),
                Avg_Qty_Active_Day=("Daily_Qty", "mean"),
                Std_Daily_Qty=("Daily_Qty", "std"),
                Max_Daily_Lines=("Daily_Lines", "max"),
                Avg_Lines_Active_Day=("Daily_Lines", "mean"),
                Max_Daily_SOs=("Daily_SOs", "max")
            )

            party_demand_df = p_base.merge(p_daily_stats, on="Party Name", how="left")
            party_demand_df["Avg_Daily_Qty (Calendar)"] = (party_demand_df["Total_Ordered_Qty"] / total_calendar_days).round(1)
            party_demand_df["Avg_Qty_Active_Day"] = party_demand_df["Avg_Qty_Active_Day"].round(1)
            party_demand_df["Avg_Daily_Lines (Calendar)"] = (party_demand_df["Order_Lines"] / total_calendar_days).round(2)
            party_demand_df["Avg_Lines_Active_Day"] = party_demand_df["Avg_Lines_Active_Day"].round(1)
            party_demand_df["Avg_Qty_Per_Line"] = (party_demand_df["Total_Ordered_Qty"] / party_demand_df["Order_Lines"]).round(1)
            party_demand_df["Avg_Qty_Per_SO"] = (party_demand_df["Total_Ordered_Qty"] / party_demand_df["Unique_SOs"]).round(1)
            party_demand_df["Order_Interval_Days"] = (total_calendar_days / party_demand_df["Active_Order_Days"]).round(1)
            party_demand_df["Demand_CV (Volatility)"] = np.where(
                party_demand_df["Avg_Qty_Active_Day"] > 0,
                (party_demand_df["Std_Daily_Qty"].fillna(0) / party_demand_df["Avg_Qty_Active_Day"]).round(2),
                0.0
            )
            party_demand_df["Demand_Profile"] = np.where(
                party_demand_df["Active_Order_Days"] >= 8,
                "Frequent / Repeat",
                np.where(party_demand_df["Active_Order_Days"] >= 3, "Periodic", "Spot / Bulk")
            )

            party_demand_df = party_demand_df.sort_values(by=["Total_Ordered_Qty", "Unique_SOs"], ascending=[False, False])

            demand_table_show = party_demand_df[[
                "Party Name", "Demand_Profile", "Unique_SOs", "Order_Lines", "Active_Order_Days",
                "Total_Ordered_Qty", "Avg_Daily_Qty (Calendar)", "Avg_Qty_Active_Day", "Max_Daily_Qty",
                "Avg_Daily_Lines (Calendar)", "Max_Daily_Lines", "Avg_Qty_Per_Line", "Avg_Qty_Per_SO",
                "Order_Interval_Days", "Demand_CV (Volatility)", "Distinct_SKUs"
            ]].copy()

            st.dataframe(demand_table_show, use_container_width=True, hide_index=True)

            col_dp1, col_dp2 = st.columns([1.6, 1.4])
            with col_dp1:
                selected_demand_party = st.selectbox(
                    "Inspect Daily Order Pattern for Party",
                    party_demand_df["Party Name"].tolist(),
                    key="demand_pattern_party_selector"
                )
            with col_dp2:
                demand_chart_metric = st.radio(
                    "Daily Metric to Plot",
                    ["Ordered Quantity (Units)", "Order Lines Count"],
                    horizontal=True,
                    key="demand_pattern_metric_radio"
                )

            p_sub_daily = p_daily[p_daily["Party Name"] == selected_demand_party].copy()
            full_cal = pd.DataFrame({"Order Date": pd.date_range(start=min_o_date, end=max_o_date, freq="D")})
            p_timeline = full_cal.merge(p_sub_daily, on="Order Date", how="left").fillna(0)
            p_timeline["Date_Str"] = p_timeline["Order Date"].dt.strftime("%Y-%m-%d")

            y_col = "Daily_Qty" if demand_chart_metric == "Ordered Quantity (Units)" else "Daily_Lines"
            y_label = "Ordered Units" if demand_chart_metric == "Ordered Quantity (Units)" else "Order Lines"
            active_avg_val = p_sub_daily[y_col].mean() if not p_sub_daily.empty else 0.0

            fig_dp = go.Figure()
            fig_dp.add_trace(go.Bar(
                x=p_timeline["Date_Str"],
                y=p_timeline[y_col],
                name=y_label,
                marker_color="#00cc96",
                hovertemplate=f"<b>Date:</b> %{{x}}<br><b>{y_label}:</b> %{{y:,.0f}}<extra></extra>"
            ))
            if active_avg_val > 0:
                fig_dp.add_hline(
                    y=active_avg_val,
                    line_width=2,
                    line_dash="dash",
                    line_color="#ff9f1c",
                    annotation_text=f"Active-Day Avg: {active_avg_val:,.1f}",
                    annotation_position="top right",
                    annotation_font_color="#ff9f1c"
                )
            fig_dp = style_plotly_fig(fig_dp, height=440)
            fig_dp.update_layout(
                title=f"Daily Order Cadence — {selected_demand_party}",
                xaxis_title="Order Date",
                yaxis_title=y_label,
                xaxis=dict(
                    type="category",
                    categoryorder="category ascending",
                    tickangle=-45,
                    automargin=True
                ),
                showlegend=False,
                margin=dict(l=20, r=20, t=70, b=90)
            )
            st.plotly_chart(fig_dp, use_container_width=True)
        else:
            st.info("No dated orders available to compute party-wise demand patterns.")

        st.divider()

        # ------------------------------------------------
        # Section: Top-X SKU Contribution & Pareto Analysis
        # ------------------------------------------------
        st.subheader("🥇 Top SKU Contribution & Pareto Analysis")

        c_skutop1, c_skutop2, c_skutop3, c_skutop4 = st.columns([1.2, 1.3, 1.1, 1.1])
        with c_skutop1:
            sku_contrib_basis = st.radio(
                "SKU Contribution Basis",
                ["Quantity (Ordered Units)", "Value (Order Amount)"],
                horizontal=False,
                key="top_sku_metric_basis"
            )
        with c_skutop2:
            sku_selection_rule = st.radio(
                "SKU Selection Method",
                ["Top X SKUs (Count)", "Target Cumulative % Share"],
                horizontal=False,
                key="top_sku_selection_rule"
            )
        with c_skutop3:
            top_x_sku_input = st.number_input(
                "Top X SKUs (e.g., 20)",
                min_value=1,
                max_value=1000,
                value=20,
                step=1,
                key="top_x_skus_input"
            )
        with c_skutop4:
            target_sku_share_pct = st.number_input(
                "Target SKU Cumulative % Share",
                min_value=1.0,
                max_value=100.0,
                value=80.0,
                step=5.0,
                key="top_sku_target_pct_input"
            )

        if sku_contrib_basis == "Value (Order Amount)" and not has_value_col:
            active_sku_col = "Ordered Qty"
            active_sku_label = "Ordered Qty (Units)"
        elif sku_contrib_basis == "Value (Order Amount)":
            active_sku_col = "Order Value"
            active_sku_label = "Order Value"
        else:
            active_sku_col = "Ordered Qty"
            active_sku_label = "Ordered Qty (Units)"

        sku_contrib = (
            filtered_orders.groupby("Item Name", as_index=False)
            .agg(
                Metric_Total=(active_sku_col, "sum"),
                Ordered_Units=("Ordered Qty", "sum"),
                Dispatched_Units=("Dispatched Qty", "sum"),
                Pending_Units=("Pending Qty", "sum"),
                Unique_SOs=("SO Number", "nunique"),
                Order_Lines=("Line_ID", "count"),
                Distinct_Customers=("Party Name", "nunique")
            )
            .sort_values(by=["Metric_Total", "Order_Lines"], ascending=[False, False])
            .reset_index(drop=True)
        )

        grand_total_sku_metric = sku_contrib["Metric_Total"].sum()
        if not sku_contrib.empty and grand_total_sku_metric > 0:
            sku_contrib["Rank"] = np.arange(1, len(sku_contrib) + 1)
            sku_contrib["Share_%"] = sku_contrib["Metric_Total"] / grand_total_sku_metric * 100
            sku_contrib["Cum_Share_%"] = sku_contrib["Share_%"].cumsum()

            if sku_selection_rule == "Top X SKUs (Count)":
                n_sku_sel = min(int(top_x_sku_input), len(sku_contrib))
                top_sku_df = sku_contrib.head(n_sku_sel).copy()
            else:
                below_sku_target = sku_contrib[sku_contrib["Cum_Share_%"] < float(target_sku_share_pct)]
                n_sku_sel = min(len(below_sku_target) + 1, len(sku_contrib))
                top_sku_df = sku_contrib.head(n_sku_sel).copy()

            other_skus_df = sku_contrib.iloc[n_sku_sel:].copy()
            top_sku_sum = top_sku_df["Metric_Total"].sum()
            other_sku_sum = other_skus_df["Metric_Total"].sum()
            top_sku_share_achieved = (top_sku_sum / grand_total_sku_metric * 100) if grand_total_sku_metric > 0 else 0.0

            ms1, ms2, ms3, ms4 = st.columns(4)
            ms1.metric("Selected Top SKUs", f"{len(top_sku_df):,} / {len(sku_contrib):,}")
            ms2.metric(f"Top {len(top_sku_df)} {active_sku_label}", f"{top_sku_sum:,.0f}")
            ms3.metric("Combined SKU Contribution %", f"{top_sku_share_achieved:.1f}%")
            ms4.metric(f"Remaining {len(other_skus_df):,} SKUs", f"{other_sku_sum:,.0f} ({100 - top_sku_share_achieved:.1f}%)")

            col_skupie, col_skubar = st.columns([1.0, 1.4])

            with col_skupie:
                if len(top_sku_df) <= 10:
                    sku_pie_labels = top_sku_df["Item Name"].tolist() + ([f"Others ({len(other_skus_df)} SKUs)"] if len(other_skus_df) > 0 else [])
                    sku_pie_values = top_sku_df["Metric_Total"].tolist() + ([other_sku_sum] if len(other_skus_df) > 0 else [])
                else:
                    sku_pie_labels = [f"Top {len(top_sku_df)} SKUs", f"Remaining {len(other_skus_df)} SKUs"]
                    sku_pie_values = [top_sku_sum, other_sku_sum]

                fig_sku_pie = go.Figure(data=[
                    go.Pie(
                        labels=sku_pie_labels,
                        values=sku_pie_values,
                        hole=0.42,
                        textinfo="percent+label",
                        textposition="inside",
                        insidetextorientation="radial",
                        marker=dict(
                            colors=px.colors.qualitative.Bold + px.colors.qualitative.Set2,
                            line=dict(color="#0E1117", width=1.5)
                        ),
                        hovertemplate="<b>%{label}</b><br>" + f"{active_sku_label}: " + "%{value:,.0f}<br>Share: %{percent}<extra></extra>"
                    )
                ])
                fig_sku_pie = style_plotly_fig(fig_sku_pie, height=500)
                fig_sku_pie.update_layout(
                    title=f"SKU Split: Top {len(top_sku_df)} SKUs vs. Others",
                    showlegend=False,
                    margin=dict(l=20, r=20, t=70, b=30)
                )
                st.plotly_chart(fig_sku_pie, use_container_width=True)

            with col_skubar:
                fig_sku_pareto = go.Figure()
                fig_sku_pareto.add_trace(go.Bar(
                    x=top_sku_df["Item Name"],
                    y=top_sku_df["Metric_Total"],
                    name=active_sku_label,
                    marker_color="#00cc96",
                    text=[f"{s:.1f}%" for s in top_sku_df["Share_%"]],
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate=(
                        "<b>Rank #%{customdata[0]}:</b> %{x}<br>"
                        f"<b>{active_sku_label}:</b> " + "%{y:,.0f}<br>"
                        "<b>Share:</b> %{customdata[1]:.2f}%<br>"
                        "<b>Cumulative Share:</b> %{customdata[2]:.2f}%<extra></extra>"
                    ),
                    customdata=np.stack([
                        top_sku_df["Rank"],
                        top_sku_df["Share_%"],
                        top_sku_df["Cum_Share_%"]
                    ], axis=-1)
                ))
                fig_sku_pareto.add_trace(go.Scatter(
                    x=top_sku_df["Item Name"],
                    y=top_sku_df["Cum_Share_%"],
                    name="Cumulative Share %",
                    yaxis="y2",
                    mode="lines+markers",
                    line=dict(color="#ff9f1c", width=2.5),
                    marker=dict(size=6, color="#ff9f1c")
                ))
                fig_sku_pareto = style_plotly_fig(fig_sku_pareto, height=500)
                fig_sku_pareto.update_layout(
                    title=f"Top {len(top_sku_df)} SKUs — Volume & Cumulative Share %",
                    xaxis_title="SKU / Item Name",
                    yaxis=dict(title=active_sku_label, rangemode="tozero", gridcolor="#2b2b2b"),
                    yaxis2=dict(
                        title="Cumulative %",
                        overlaying="y",
                        side="right",
                        range=[0, 108],
                        showgrid=False,
                        color="#ff9f1c"
                    ),
                    xaxis=dict(
                        type="category",
                        categoryorder="array",
                        categoryarray=top_sku_df["Item Name"].tolist(),
                        tickangle=-45,
                        tickfont=dict(size=10),
                        automargin=True
                    ),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
                    margin=dict(l=20, r=40, t=75, b=140)
                )
                st.plotly_chart(fig_sku_pareto, use_container_width=True)

            with st.expander(f"📋 View Top {len(top_sku_df)} SKUs Contribution List", expanded=False):
                top_sku_list_disp = top_sku_df[[
                    "Rank", "Item Name", "Ordered_Units", "Dispatched_Units", "Pending_Units",
                    "Share_%", "Cum_Share_%", "Unique_SOs", "Order_Lines", "Distinct_Customers"
                ]].copy()
                if active_sku_col == "Order Value":
                    top_sku_list_disp.insert(2, "Order Value", top_sku_df["Metric_Total"].round(2))
                top_sku_list_disp["Share_%"] = top_sku_list_disp["Share_%"].round(2)
                top_sku_list_disp["Cum_Share_%"] = top_sku_list_disp["Cum_Share_%"].round(2)
                st.dataframe(top_sku_list_disp, use_container_width=True, hide_index=True)

        st.divider()

        # ------------------------------------------------
        # Section: SKU-Wise Demand Pattern, Cadence & Volatility
        # ------------------------------------------------
        st.subheader("📈 SKU-Wise Demand Pattern, Cadence & Volatility")

        if not valid_demand_orders.empty:
            st.markdown(
                f"Evaluates SKU demand frequency, daily peaks, customer breadth, and Syntetos-Boylan demand classification (`Smooth`, `Erratic`, `Intermittent`, `Lumpy`) across the **{total_calendar_days}-day** order window (`{min_o_date.strftime('%Y-%m-%d')}` to `{max_o_date.strftime('%Y-%m-%d')}`)."
            )

            s_base = valid_demand_orders.groupby("Item Name", as_index=False).agg(
                Unique_SOs=("SO Number", "nunique"),
                Order_Lines=("Line_ID", "count"),
                Active_Order_Days=("Order Date", "nunique"),
                Distinct_Customers=("Party Name", "nunique"),
                Total_Ordered_Qty=("Ordered Qty", "sum"),
                Total_Dispatched_Qty=("Dispatched Qty", "sum"),
                Total_Pending_Qty=("Pending Qty", "sum"),
                First_Order_Date=("Order Date", "min"),
                Last_Order_Date=("Order Date", "max")
            )

            s_daily = valid_demand_orders.groupby(["Item Name", "Order Date"], as_index=False).agg(
                Daily_Qty=("Ordered Qty", "sum"),
                Daily_Lines=("Line_ID", "count"),
                Daily_SOs=("SO Number", "nunique")
            )
            s_daily_stats = s_daily.groupby("Item Name", as_index=False).agg(
                Max_Daily_Qty=("Daily_Qty", "max"),
                Avg_Qty_Active_Day=("Daily_Qty", "mean"),
                Std_Daily_Qty=("Daily_Qty", "std"),
                Max_Daily_Lines=("Daily_Lines", "max"),
                Avg_Lines_Active_Day=("Daily_Lines", "mean")
            )

            sku_demand_df = s_base.merge(s_daily_stats, on="Item Name", how="left")
            sku_demand_df["Avg_Daily_Qty (Calendar)"] = (sku_demand_df["Total_Ordered_Qty"] / total_calendar_days).round(1)
            sku_demand_df["Avg_Qty_Active_Day"] = sku_demand_df["Avg_Qty_Active_Day"].round(1)
            sku_demand_df["Avg_Daily_Lines (Calendar)"] = (sku_demand_df["Order_Lines"] / total_calendar_days).round(2)
            sku_demand_df["Avg_Qty_Per_Line"] = (sku_demand_df["Total_Ordered_Qty"] / sku_demand_df["Order_Lines"]).round(1)
            sku_demand_df["Avg_Qty_Per_SO"] = (sku_demand_df["Total_Ordered_Qty"] / sku_demand_df["Unique_SOs"]).round(1)
            sku_demand_df["Order_Interval_Days (ADI)"] = (total_calendar_days / sku_demand_df["Active_Order_Days"]).round(1)
            sku_demand_df["Demand_CV (Volatility)"] = np.where(
                sku_demand_df["Avg_Qty_Active_Day"] > 0,
                (sku_demand_df["Std_Daily_Qty"].fillna(0) / sku_demand_df["Avg_Qty_Active_Day"]).round(2),
                0.0
            )
            cv_sq = sku_demand_df["Demand_CV (Volatility)"] ** 2
            adi_val = sku_demand_df["Order_Interval_Days (ADI)"]

            # Syntetos-Boylan Demand Classification (adapted for daily order window)
            sku_demand_df["Demand_Class"] = np.where(
                (adi_val <= 5.0) & (cv_sq < 0.49),
                "Smooth (Steady Runner)",
                np.where(
                    (adi_val <= 5.0) & (cv_sq >= 0.49),
                    "Erratic (High Volume Swings)",
                    np.where(
                        (adi_val > 5.0) & (cv_sq < 0.49),
                        "Intermittent (Sporadic Steady)",
                        "Lumpy (Sporadic & Spiky)"
                    )
                )
            )

            sku_demand_df = sku_demand_df.sort_values(by=["Total_Ordered_Qty", "Active_Order_Days"], ascending=[False, False])

            # Summary badges by Demand Class
            class_counts = sku_demand_df["Demand_Class"].value_counts()
            dc1, dc2, dc3, dc4 = st.columns(4)
            dc1.metric("Smooth (Steady Runners)", f"{class_counts.get('Smooth (Steady Runner)', 0):,} SKUs")
            dc2.metric("Erratic (High Swings)", f"{class_counts.get('Erratic (High Volume Swings)', 0):,} SKUs")
            dc3.metric("Intermittent (Sporadic Steady)", f"{class_counts.get('Intermittent (Sporadic Steady)', 0):,} SKUs")
            dc4.metric("Lumpy (Sporadic & Spiky)", f"{class_counts.get('Lumpy (Sporadic & Spiky)', 0):,} SKUs")

            selected_demand_class = st.selectbox(
                "Filter SKU Demand Table by Demand Classification",
                ["All Demand Classes"] + sorted(sku_demand_df["Demand_Class"].unique().tolist()),
                key="sku_demand_class_filter"
            )

            sku_demand_filtered = (
                sku_demand_df[sku_demand_df["Demand_Class"] == selected_demand_class]
                if selected_demand_class != "All Demand Classes"
                else sku_demand_df
            )

            sku_demand_table_show = sku_demand_filtered[[
                "Item Name", "Demand_Class", "Unique_SOs", "Order_Lines", "Active_Order_Days",
                "Distinct_Customers", "Total_Ordered_Qty", "Avg_Daily_Qty (Calendar)",
                "Avg_Qty_Active_Day", "Max_Daily_Qty", "Avg_Qty_Per_Line", "Avg_Qty_Per_SO",
                "Order_Interval_Days (ADI)", "Demand_CV (Volatility)"
            ]].copy()

            st.dataframe(sku_demand_table_show, use_container_width=True, hide_index=True)

            # SKU-Specific Daily Order Pattern Drilldown Chart (Stacked by On-Time vs Delayed > Threshold vs Pending)
            col_sdp1, col_sdp2 = st.columns([1.6, 1.4])
            with col_sdp1:
                sku_drill_pool = sku_demand_filtered["Item Name"].tolist() if not sku_demand_filtered.empty else sku_demand_df["Item Name"].tolist()
                selected_demand_sku = st.selectbox(
                    "Inspect Daily Demand Pattern for SKU",
                    sku_drill_pool,
                    key="demand_pattern_sku_selector"
                )
            with col_sdp2:
                sku_demand_chart_metric = st.radio(
                    "Daily SKU Metric to Plot",
                    ["Ordered Quantity (Units)", "Order Lines Count"],
                    horizontal=True,
                    key="sku_demand_pattern_metric_radio"
                )

            sku_orders_detail = valid_demand_orders[valid_demand_orders["Item Name"] == selected_demand_sku].copy()
            sku_orders_detail["Is_Delayed_Line"] = (
                (sku_orders_detail["Late Dispatched Qty"] > 0)
                | ((sku_orders_detail["Pending Qty"] > 0) & (sku_orders_detail["Days to Latest Dispatch"] > int(target_dispatch_days)))
            )

            full_cal_sku = pd.DataFrame({"Order Date": pd.date_range(start=min_o_date, end=max_o_date, freq="D")})
            s_sub_daily = s_daily[s_daily["Item Name"] == selected_demand_sku].copy()

            fig_sdp = go.Figure()
            if sku_demand_chart_metric == "Ordered Quantity (Units)":
                daily_split = sku_orders_detail.groupby("Order Date", as_index=False).agg(
                    On_Time_Units=("On-Time Dispatched Qty", "sum"),
                    Delayed_Units=("Late Dispatched Qty", "sum"),
                    Pending_Units=("Pending Qty", "sum"),
                    Total_Units=("Ordered Qty", "sum")
                )
                s_timeline = full_cal_sku.merge(daily_split, on="Order Date", how="left").fillna(0)
                s_timeline["Date_Str"] = s_timeline["Order Date"].dt.strftime("%Y-%m-%d")
                sy_label = "Ordered Units"
                s_active_avg_val = s_sub_daily["Daily_Qty"].mean() if not s_sub_daily.empty else 0.0

                fig_sdp.add_trace(go.Bar(
                    x=s_timeline["Date_Str"],
                    y=s_timeline["On_Time_Units"],
                    name=f"Dispatched Within Threshold (≤ {int(target_dispatch_days)}d)",
                    marker_color="#3399ff",
                    hovertemplate="<b>Order Date:</b> %{x}<br><b>Dispatched ≤ Threshold:</b> %{y:,.0f} units<extra></extra>"
                ))
                fig_sdp.add_trace(go.Bar(
                    x=s_timeline["Date_Str"],
                    y=s_timeline["Delayed_Units"],
                    name=f"Dispatched After Threshold (> {int(target_dispatch_days)}d)",
                    marker_color="#ff595e",
                    hovertemplate="<b>Order Date:</b> %{x}<br><b>Dispatched After Threshold:</b> %{y:,.0f} units<extra></extra>"
                ))
                fig_sdp.add_trace(go.Bar(
                    x=s_timeline["Date_Str"],
                    y=s_timeline["Pending_Units"],
                    name="Pending / Unfulfilled Units",
                    marker_color="#ffd166",
                    hovertemplate="<b>Order Date:</b> %{x}<br><b>Pending Units:</b> %{y:,.0f} units<extra></extra>"
                ))
            else:
                daily_line_split = sku_orders_detail.groupby("Order Date", as_index=False).agg(
                    Delayed_Lines=("Is_Delayed_Line", "sum"),
                    Total_Lines=("Line_ID", "count")
                )
                daily_line_split["On_Time_Lines"] = daily_line_split["Total_Lines"] - daily_line_split["Delayed_Lines"]
                s_timeline = full_cal_sku.merge(daily_line_split, on="Order Date", how="left").fillna(0)
                s_timeline["Date_Str"] = s_timeline["Order Date"].dt.strftime("%Y-%m-%d")
                sy_label = "Order Lines"
                s_active_avg_val = s_sub_daily["Daily_Lines"].mean() if not s_sub_daily.empty else 0.0

                fig_sdp.add_trace(go.Bar(
                    x=s_timeline["Date_Str"],
                    y=s_timeline["On_Time_Lines"],
                    name=f"Order Lines Within Threshold (≤ {int(target_dispatch_days)}d)",
                    marker_color="#3399ff",
                    hovertemplate="<b>Order Date:</b> %{x}<br><b>Within Threshold Lines:</b> %{y:,.0f}<extra></extra>"
                ))
                fig_sdp.add_trace(go.Bar(
                    x=s_timeline["Date_Str"],
                    y=s_timeline["Delayed_Lines"],
                    name=f"Order Lines Delayed (> {int(target_dispatch_days)}d)",
                    marker_color="#ff595e",
                    hovertemplate="<b>Order Date:</b> %{x}<br><b>Delayed Lines:</b> %{y:,.0f}<extra></extra>"
                ))

            if s_active_avg_val > 0:
                fig_sdp.add_hline(
                    y=s_active_avg_val,
                    line_width=2,
                    line_dash="dash",
                    line_color="#ff9f1c",
                    annotation_text=f"Active-Day Avg: {s_active_avg_val:,.1f}",
                    annotation_position="top right",
                    annotation_font_color="#ff9f1c"
                )
            fig_sdp = style_plotly_fig(fig_sdp, height=470)
            fig_sdp.update_layout(
                barmode="stack",
                title=f"Daily SKU Demand Pattern (On-Time vs. Dispatched After {int(target_dispatch_days)}d Threshold) — {selected_demand_sku}",
                xaxis_title="Order Date",
                yaxis_title=sy_label,
                xaxis=dict(
                    type="category",
                    categoryorder="category ascending",
                    tickangle=-45,
                    automargin=True
                ),
                legend=dict(
                    orientation="h",
                    yanchor="bottom",
                    y=1.02,
                    xanchor="right",
                    x=1.0
                ),
                margin=dict(l=20, r=20, t=80, b=90)
            )
            st.plotly_chart(fig_sdp, use_container_width=True)

            # ------------------------------------------------
            # Selected SKU Consolidated Summary & Customer × Date Breakdown
            # ------------------------------------------------
            if not sku_orders_detail.empty:
                st.markdown(f"#### 📋 Consolidated Summary & Customer-Wise Order Breakdown — `{selected_demand_sku}`")

                cons_ordered = sku_orders_detail["Ordered Qty"].sum()
                cons_dispatched = sku_orders_detail["Dispatched Qty"].sum()
                cons_late_disp = sku_orders_detail["Late Dispatched Qty"].sum()
                cons_pending = sku_orders_detail["Pending Qty"].sum()
                cons_lines = len(sku_orders_detail)
                cons_sos = sku_orders_detail["SO Number"].nunique()
                cons_custs = sku_orders_detail["Party Name"].nunique()
                cons_days = sku_orders_detail["Order Date"].nunique()

                sc1, sc2, sc3, sc4, sc5 = st.columns(5)
                sc1.metric("Consolidated Ordered Qty", f"{int(cons_ordered):,} units", f"{cons_lines:,} lines / {cons_sos:,} SOs")
                sc2.metric("Consolidated Dispatched", f"{int(cons_dispatched):,} units", f"{int(cons_late_disp):,} units > {int(target_dispatch_days)}d")
                sc3.metric("Consolidated Pending", f"{int(cons_pending):,} units")
                sc4.metric("Active Order Days", f"{cons_days:,} days")
                sc5.metric("Ordering Customers", f"{cons_custs:,} parties")

                # Customer × Order Date Pivot Matrix with Total as First Data Column
                sku_orders_detail["Date_Str"] = sku_orders_detail["Order Date"].dt.strftime("%Y-%m-%d")
                matrix_val_col = "Ordered Qty" if sku_demand_chart_metric == "Ordered Quantity (Units)" else "Line_ID"
                matrix_agg_fn = "sum" if sku_demand_chart_metric == "Ordered Quantity (Units)" else "count"
                total_col_label = "Total Ordered Qty" if sku_demand_chart_metric == "Ordered Quantity (Units)" else "Total Order Lines"

                cust_date_matrix = sku_orders_detail.pivot_table(
                    index="Party Name",
                    columns="Date_Str",
                    values=matrix_val_col,
                    aggfunc=matrix_agg_fn,
                    fill_value=0
                )

                date_cols_sorted = sorted(cust_date_matrix.columns.tolist())
                cust_date_matrix[total_col_label] = cust_date_matrix[date_cols_sorted].sum(axis=1)
                ordered_cols = [total_col_label] + date_cols_sorted
                cust_date_matrix = (
                    cust_date_matrix[ordered_cols]
                    .sort_values(by=total_col_label, ascending=False)
                    .reset_index()
                )

                total_row = {"Party Name": "TOTAL (All Customers)"}
                for c in ordered_cols:
                    total_row[c] = cust_date_matrix[c].sum()
                cust_date_matrix = pd.concat([cust_date_matrix, pd.DataFrame([total_row])], ignore_index=True)

                st.markdown(f"**Customer × Date Order Matrix ({sku_demand_chart_metric})**")
                st.dataframe(cust_date_matrix, use_container_width=True, hide_index=True)

                # Line-by-Line Chronological Order Log with Number of Dispatches & Light Red Row Highlight
                with st.expander(f"View Individual Customer Orders for `{selected_demand_sku}` ({cons_lines} lines)", expanded=True):
                    sku_line_log = sku_orders_detail[[
                        "Date_Str", "Party Name", "SO Number", "PO / Order Ref",
                        "Ordered Qty", "Dispatched Qty", "Late Dispatched Qty", "Pending Qty",
                        "Dispatch Count", "Dispatched after threshold days", "Report Section", "Status"
                    ]].rename(columns={
                        "Date_Str": "Order Date",
                        "Late Dispatched Qty": f"Late Qty (> {int(target_dispatch_days)}d)",
                        "Dispatch Count": "Number of Dispatches"
                    }).sort_values(by=["Order Date", "Party Name"]).reset_index(drop=True)

                    def highlight_threshold_delay(row):
                        if row["Dispatched after threshold days"] == "Yes":
                            return ["background-color: rgba(255, 89, 94, 0.28); color: #ffffff"] * len(row)
                        return [""] * len(row)

                    styled_sku_log = sku_line_log.style.apply(highlight_threshold_delay, axis=1)
                    st.dataframe(styled_sku_log, use_container_width=True, hide_index=True)

                # ------------------------------------------------
                # PO / SO Dispatch Details Lookup Table
                # ------------------------------------------------
                st.markdown("#### 🔍 PO / SO Dispatch Details Lookup")
                col_lkp1, col_lkp2, col_lkp3 = st.columns([1.3, 1.4, 0.9])
                with col_lkp1:
                    po_so_text_query = st.text_input(
                        "Enter PO / Order Ref or SO Number (partial or exact)",
                        value="",
                        placeholder="e.g., SO/940/26-27 or POP/00594",
                        key="po_so_dispatch_lookup_text"
                    ).strip()
                with col_lkp2:
                    sku_so_options = ["(Select from this SKU's SO / PO list)"] + sorted(
                        sku_orders_detail["SO Number"].dropna().unique().tolist()
                    )
                    selected_so_dropdown = st.selectbox(
                        "Or Pick an SO Number from Selected SKU",
                        sku_so_options,
                        key="po_so_dispatch_lookup_dropdown"
                    )
                with col_lkp3:
                    st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                    filter_selected_sku_only = st.checkbox(
                        f"Selected SKU only ({selected_demand_sku[:22]}...)" if len(selected_demand_sku) > 22 else f"Selected SKU only ({selected_demand_sku})",
                        value=True,
                        key="po_so_lookup_selected_sku_only"
                    )

                lookup_token = po_so_text_query if po_so_text_query != "" else (
                    selected_so_dropdown if selected_so_dropdown != "(Select from this SKU's SO / PO list)" else ""
                )

                if lookup_token != "":
                    matched_orders = filtered_orders[
                        filtered_orders["SO Number"].astype(str).str.contains(lookup_token, case=False, na=False, regex=False)
                        | filtered_orders["PO / Order Ref"].astype(str).str.contains(lookup_token, case=False, na=False, regex=False)
                    ].copy()

                    if filter_selected_sku_only:
                        matched_orders = matched_orders[matched_orders["Item Name"] == selected_demand_sku].copy()

                    if not matched_orders.empty:
                        scope_note = f" — `{selected_demand_sku}` only" if filter_selected_sku_only else " — All SKUs on Order"
                        st.markdown(f"**Matched Order Line(s) for `{lookup_token}` ({len(matched_orders)} line(s){scope_note})**")
                        matched_order_disp = matched_orders[[
                            "Order Date", "SO Number", "PO / Order Ref", "Party Name", "Item Name",
                            "Ordered Qty", "Dispatched Qty", "Late Dispatched Qty", "Pending Qty",
                            "Dispatch Count", "Dispatched after threshold days", "Status"
                        ]].copy()
                        matched_order_disp["Order Date"] = matched_order_disp["Order Date"].dt.strftime("%Y-%m-%d").fillna("-")
                        matched_order_disp = matched_order_disp.rename(columns={
                            "Late Dispatched Qty": f"Late Qty (> {int(target_dispatch_days)}d)",
                            "Dispatch Count": "Number of Dispatches"
                        })
                        st.dataframe(
                            matched_order_disp.style.apply(highlight_threshold_delay, axis=1),
                            use_container_width=True,
                            hide_index=True
                        )

                        matched_dispatches = filtered_dispatches[
                            filtered_dispatches["Line_ID"].isin(matched_orders["Line_ID"].unique())
                        ].copy()

                        if not matched_dispatches.empty:
                            matched_dispatches["Dispatched after threshold days"] = np.where(
                                matched_dispatches["Days from Order to Dispatch"] > int(target_dispatch_days),
                                "Yes",
                                "No"
                            )
                            disp_lookup_table = matched_dispatches[[
                                "SO Number", "PO / Order Ref", "Party Name", "Item Name",
                                "Order Date", "Tranche #", "Invoice Ref", "Dispatch Date",
                                "Dispatched Qty", "Cumulative Dispatched", "Ordered Qty",
                                "Cumulative Fill %", "Days from Order to Dispatch",
                                "Dispatched after threshold days"
                            ]].sort_values(by=["Order Date", "SO Number", "Tranche #"]).copy()

                            for dcol in ["Order Date", "Dispatch Date"]:
                                disp_lookup_table[dcol] = disp_lookup_table[dcol].dt.strftime("%Y-%m-%d").fillna("-")

                            st.markdown(f"**Invoice / Consignment Dispatch Tranches for `{lookup_token}` ({len(disp_lookup_table)} tranche(s){scope_note})**")
                            st.dataframe(
                                disp_lookup_table.style.apply(highlight_threshold_delay, axis=1),
                                use_container_width=True,
                                hide_index=True
                            )
                        else:
                            st.info(f"No GST Sales dispatch tranches recorded yet for `{lookup_token}` (0% dispatched / pending).")
                    else:
                        st.warning(
                            f"No Sales Order or PO matching `{lookup_token}` found"
                            + (f" for `{selected_demand_sku}` (uncheck **Selected SKU only** to search all items)." if filter_selected_sku_only else " in the current order book.")
                        )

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
                "#00cc96", "#3399ff", "#ffd166", "#ff9f1c",
                "#ff595e", "#d90429", "#9b5de5", "#f15bb5"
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
            fig_aging = style_plotly_fig(fig_aging, height=620)
            fig_aging.update_layout(
                barmode="stack",
                title=f"Daily Open Pending Quantity by Order Age ({window_title_tag}){filter_suffix}",
                xaxis_title="Calendar Date",
                yaxis_title="Open Pending Quantity (Units)",
                xaxis=dict(
                    type="category",
                    categoryorder="category ascending",
                    tickangle=-45,
                    automargin=True
                ),
                legend=dict(
                    orientation="h",
                    yanchor="bottom",
                    y=1.02,
                    xanchor="right",
                    x=1.0
                ),
                margin=dict(l=20, r=20, t=80, b=90)
            )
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

        col_sku1, col_sku2 = st.columns([1.2, 1.8])
        with col_sku1:
            sku_display_limit = st.selectbox(
                "SKUs to Display in Chart",
                ["Top 25 SKUs", "Top 50 SKUs", "All SKUs (Scrollable)"],
                index=0,
                key="sku_chart_limit"
            )
        with col_sku2:
            sku_sort_metric = st.radio(
                "Sort Chart By",
                ["Pending Qty", "Ordered Qty", "Dispatched Qty"],
                horizontal=True,
                key="sku_chart_sort"
            )

        sort_col_map = {
            "Pending Qty": "Total_Pending_Qty",
            "Ordered Qty": "Total_Ordered_Qty",
            "Dispatched Qty": "Total_Dispatched_Qty"
        }
        chart_sku_df = sku_summary.sort_values(by=sort_col_map[sku_sort_metric], ascending=False)
        if sku_display_limit == "Top 25 SKUs":
            chart_sku_df = chart_sku_df.head(25)
        elif sku_display_limit == "Top 50 SKUs":
            chart_sku_df = chart_sku_df.head(50)

        fig_sku = go.Figure()
        fig_sku.add_trace(go.Bar(
            y=chart_sku_df["Item Name"],
            x=chart_sku_df["Total_Dispatched_Qty"],
            name="Dispatched Qty",
            orientation="h",
            marker_color="#00cc96"
        ))
        fig_sku.add_trace(go.Bar(
            y=chart_sku_df["Item Name"],
            x=chart_sku_df["Total_Pending_Qty"],
            name="Pending Qty",
            orientation="h",
            marker_color="#3399ff"
        ))

        sku_height = max(450, len(chart_sku_df) * 24 + 130)
        fig_sku = style_plotly_fig(fig_sku, height=sku_height)
        fig_sku.update_layout(
            barmode="stack",
            title=f"Dispatched vs. Pending Quantity by SKU ({sku_display_limit})",
            xaxis_title="Units",
            yaxis_title="SKU / Item Name",
            yaxis=dict(autorange="reversed", tickfont=dict(size=11)),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
            margin=dict(l=20, r=20, t=70, b=50)
        )

        if sku_display_limit == "All SKUs (Scrollable)" and len(chart_sku_df) > 30:
            with st.container(height=750):
                st.plotly_chart(fig_sku, use_container_width=True)
        else:
            st.plotly_chart(fig_sku, use_container_width=True)

        st.dataframe(sku_summary, use_container_width=True, hide_index=True)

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
                df_source.dropna(subset=["Payment Due Date"])
                .groupby(["Payment Due Date", "Party Name"], as_index=False)[metric]
                .sum()
                .sort_values(by="Payment Due Date")
            )
            due_grouped["Due_Date_Str"] = due_grouped["Payment Due Date"].dt.strftime("%Y-%m-%d")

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

            fig_c = style_plotly_fig(fig_c, height=680)
            fig_c.update_layout(
                barmode="stack",
                title=f"{metric} Due on Each Payment Due Date (Stacked by Customer)",
                xaxis_title="Payment Due Date",
                yaxis_title=metric,
                xaxis=dict(
                    type="category",
                    categoryorder="category ascending",
                    tickangle=-45,
                    automargin=True
                ),
                margin=dict(l=20, r=20, t=60, b=160)
            )
            return fig_c

        if date_axis_choice == "PO Date (by SKU) & Payment Due Date (by Customer)":
            po_grouped = (
                filtered_orders.dropna(subset=["Order Date"])
                .groupby(["Order Date", "Item Name"], as_index=False)[qty_metric]
                .sum()
                .sort_values(by="Order Date")
            )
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

            fig_po = style_plotly_fig(fig_po, height=680)
            fig_po.update_layout(
                barmode="stack",
                title=f"{qty_metric} Placed on Each PO / Order Date (Stacked by SKU)",
                xaxis_title="PO / Order Date",
                yaxis_title=qty_metric,
                xaxis=dict(
                    type="category",
                    categoryorder="category ascending",
                    tickangle=-45,
                    automargin=True
                ),
                margin=dict(l=20, r=20, t=60, b=160)
            )
            st.plotly_chart(fig_po, use_container_width=True)

            st.markdown(f"**Payment Due Schedule ({qty_metric} Stacked by Customer Name)**")
            fig_due = build_customer_due_chart(filtered_orders, qty_metric)
            st.plotly_chart(fig_due, use_container_width=True)

        else:
            fig_due = build_customer_due_chart(filtered_orders, qty_metric)
            st.plotly_chart(fig_due, use_container_width=True)

        with st.expander("View PO Date vs. Target Dispatch & Payment Due Schedule Table"):
            sched_df = filtered_orders[[
                "Report Section", "Order Date", "Target Dispatch Date", "Payment Due Date",
                "PO / Order Ref", "SO Number", "Party Name", "Item Name",
                "Ordered Qty", "Dispatched Qty", "Pending Qty", "Dispatch SLA Status", "Status"
            ]].sort_values(by=["Order Date", "Item Name"]).copy()
            for dcol in ["Order Date", "Target Dispatch Date", "Payment Due Date"]:
                sched_df[dcol] = sched_df[dcol].dt.strftime("%Y-%m-%d").fillna("-")
            st.dataframe(sched_df, use_container_width=True, hide_index=True)

        st.divider()

        # ------------------------------------------------
        # Fulfillment & Lead Time Visualizations
        # ------------------------------------------------
        col_chart1, col_chart2 = st.columns(2)

        with col_chart1:
            st.markdown("**Order Status Breakdown**")
            status_counts = filtered_orders["Status"].value_counts().reset_index()
            status_counts.columns = ["Status", "Count"]
            color_lookup = {
                "Unfulfilled (Pending)": "#ff6b6b",
                "Partially Delivered": "#ffa502",
                "Completed": "#00cc96",
                "Short-Closed / Cancelled": "#9b5de5"
            }
            fig_status = go.Figure(data=[
                go.Bar(
                    x=status_counts["Status"],
                    y=status_counts["Count"],
                    marker_color=[color_lookup.get(s, "#3399ff") for s in status_counts["Status"]],
                    text=status_counts["Count"],
                    textposition="auto"
                )
            ])
            fig_status = style_plotly_fig(fig_status, height=480)
            fig_status.update_layout(
                title="Order Lines by Fulfillment Status",
                xaxis_title="Status",
                yaxis_title="Order Lines",
                margin=dict(l=20, r=20, t=60, b=60)
            )
            st.plotly_chart(fig_status, use_container_width=True)

        with col_chart2:
            st.markdown("**Partial Dispatch Lead Time Distribution (Days from Order)**")
            if not filtered_dispatches.empty:
                fig_lt = go.Figure(data=[
                    go.Histogram(
                        x=filtered_dispatches["Days from Order to Dispatch"],
                        nbinsx=15,
                        marker_color="rgba(173, 216, 230, 0.8)",
                        marker_line=dict(color="#3399ff", width=2),
                        name="Dispatch Tranches"
                    )
                ])
                fig_lt.add_vline(
                    x=int(target_dispatch_days),
                    line_width=2,
                    line_dash="dash",
                    line_color="#ff9f1c",
                    annotation_text=f"Target: {int(target_dispatch_days)}d",
                    annotation_position="top right",
                    annotation_font_color="#ff9f1c"
                )
                fig_lt = style_plotly_fig(fig_lt, height=480)
                fig_lt.update_layout(
                    title="Days Taken for Partial Consignment Dispatches",
                    xaxis_title="Days from Order Date",
                    yaxis_title="Number of Dispatches",
                    margin=dict(l=20, r=20, t=60, b=60)
                )
                st.plotly_chart(fig_lt, use_container_width=True)
            else:
                st.info("No partial or complete dispatches recorded in the filtered selection to plot lead times.")

        st.divider()

        # ------------------------------------------------
        # Tabbed Analytical Tables
        # ------------------------------------------------
        tab_all, tab_cleared, tab_partial, tab_tranches, tab_parties = st.tabs([
            "📋 All Order Lines & Duration",
            "✅ Sales Orders Cleared",
            "🚚 Partial Consignment Tracker",
            "🧾 Dispatch Tranche Log (Invoices)",
            "🏢 Customer / Party Account Summary"
        ])

        with tab_all:
            st.markdown("Complete view of all extracted Sales Order lines (Outstanding + Cleared), fulfillment percentages, and delivery durations.")
            display_orders = filtered_orders.drop(columns=["Line_ID"]).copy()
            for dcol in ["Order Date", "Target Dispatch Date", "Payment Due Date", "First Dispatch Date", "Latest Dispatch Date"]:
                display_orders[dcol] = display_orders[dcol].dt.strftime("%Y-%m-%d").fillna("-")
            st.dataframe(display_orders, use_container_width=True, hide_index=True)

        with tab_cleared:
            st.markdown("All orders from the `Sales Orders Cleared` section (and any orders with zero remaining pending quantity).")
            if not cleared_orders.empty:
                cleared_tab_df = cleared_orders.drop(columns=["Line_ID"]).copy()
                for dcol in ["Order Date", "Target Dispatch Date", "Payment Due Date", "First Dispatch Date", "Latest Dispatch Date"]:
                    cleared_tab_df[dcol] = cleared_tab_df[dcol].dt.strftime("%Y-%m-%d").fillna("-")
                st.dataframe(cleared_tab_df, use_container_width=True, hide_index=True)
            else:
                st.info("No cleared orders found for the current filter selection.")

        with tab_partial:
            st.markdown("Orders that have received at least one partial dispatch, showing elapsed days from Order Date to 1st Dispatch and Latest Dispatch.")
            partial_df = filtered_orders[filtered_orders["Dispatch Count"] > 0].copy()
            if not partial_df.empty:
                for dcol in ["Order Date", "Target Dispatch Date", "Payment Due Date", "First Dispatch Date", "Latest Dispatch Date"]:
                    partial_df[dcol] = partial_df[dcol].dt.strftime("%Y-%m-%d").fillna("-")
                cols_partial = [
                    "Report Section", "SO Number", "PO / Order Ref", "Party Name", "Item Name",
                    "Ordered Qty", "Dispatched Qty", "Pending Qty", "Fill %",
                    "Order Date", "Target Dispatch Date", "First Dispatch Date", "Days to 1st Partial Delivery",
                    "Latest Dispatch Date", "Days to Latest Dispatch", "Days to Complete Delivery",
                    "Dispatch SLA Status", "Status"
                ]
                st.dataframe(partial_df[cols_partial], use_container_width=True, hide_index=True)
            else:
                st.info("No orders with partial or complete dispatches found.")

        with tab_tranches:
            st.markdown("Granular breakdown of every GST Sales dispatch tranche against its parent Sales Order.")
            if not filtered_dispatches.empty:
                disp_show = filtered_dispatches.drop(columns=["Line_ID"]).copy()
                for dcol in ["Order Date", "Target Dispatch Date", "Payment Due Date", "Dispatch Date"]:
                    disp_show[dcol] = disp_show[dcol].dt.strftime("%Y-%m-%d").fillna("-")
                st.dataframe(disp_show, use_container_width=True, hide_index=True)
            else:
                st.info("No dispatch tranches available for the selected filters.")

        with tab_parties:
            st.markdown("Aggregated performance across Customer Accounts.")
            party_summary = filtered_orders.groupby("Party Name", as_index=False).agg(
                Total_Orders=("SO Number", "count"),
                Cleared_Orders=("Status", lambda s: (s == "Completed").sum()),
                On_Time_Cleared=("Dispatch SLA Status", lambda s: (s == "On-Time").sum()),
                Total_Ordered_Qty=("Ordered Qty", "sum"),
                Total_Dispatched_Qty=("Dispatched Qty", "sum"),
                Total_Pending_Qty=("Pending Qty", "sum"),
                Avg_Days_to_1st_Partial=("Days to 1st Partial Delivery", "mean"),
                Avg_Days_to_Latest_Dispatch=("Days to Latest Dispatch", "mean"),
                Avg_Days_to_Complete=("Days to Complete Delivery", "mean")
            )
            party_summary["Fill Rate %"] = np.where(
                party_summary["Total_Ordered_Qty"] > 0,
                np.round(party_summary["Total_Dispatched_Qty"] / party_summary["Total_Ordered_Qty"] * 100, 1),
                0.0
            )
            party_summary[f"On-Time Clearance % (≤{int(target_dispatch_days)}d)"] = np.where(
                party_summary["Cleared_Orders"] > 0,
                np.round(party_summary["On_Time_Cleared"] / party_summary["Cleared_Orders"] * 100, 1),
                np.nan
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
            if not valid_demand_orders.empty:
                demand_table_show.to_excel(writer, index=False, sheet_name="Party_Demand_Patterns")
                sku_demand_df.drop(columns=["Std_Daily_Qty"]).to_excel(writer, index=False, sheet_name="SKU_Demand_Patterns")
            df_orders.drop(columns=["Line_ID"]).to_excel(writer, index=False, sheet_name="Order_Level_Summary")
            df_orders[df_orders["Report Section"] == "Sales Orders Outstanding"].drop(columns=["Line_ID"]).to_excel(
                writer, index=False, sheet_name="Sales_Orders_Outstanding"
            )
            df_orders[df_orders["Report Section"] == "Sales Orders Cleared"].drop(columns=["Line_ID"]).to_excel(
                writer, index=False, sheet_name="Sales_Orders_Cleared"
            )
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
