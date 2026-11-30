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
# Tally Sales Order Book Parser
# ------------------------------------------------
def parse_sales_order_book(uploaded_file):
    if uploaded_file.name.endswith('.csv'):
        raw_df = pd.read_csv(uploaded_file, header=None)
    else:
        raw_df = pd.read_excel(uploaded_file, header=None)

    # Locate the table header row dynamically
    header_idx = None
    for idx, row in raw_df.iterrows():
        c0 = str(row[0]).strip() if pd.notna(row[0]) else ""
        c1 = str(row[1]).strip() if pd.notna(row[1]) else ""
        if c0 == "Date" and c1 == "Order Number":
            header_idx = idx
            break

    if header_idx is None:
        raise ValueError("Could not locate standard 'Date' and 'Order Number' headers in the uploaded sheet.")

    records = []
    current_order = None

    for idx in range(header_idx + 1, len(raw_df)):
        row = raw_df.iloc[idx]
        col0 = row[0]  # Date (PO / Order Date)
        col1 = str(row[1]).strip() if pd.notna(row[1]) else ""  # Order Number / Voucher Type
        col2 = row[2]  # Dispatch Date
        col3 = str(row[3]).strip() if pd.notna(row[3]) else ""  # Party's Name / Voucher Ref
        col4 = row[4]  # Name of Item (on master row) or Qty (on sub-rows)
        col5 = row[5]  # Ordered Quantity
        col6 = row[6]  # Pending Quantity
        col7 = row[7]  # Party Date Due on
        col8 = str(row[8]).strip() if pd.notna(row[8]) else ""  # OverDue

        # Skip section banners or grand total footer
        if pd.isna(col0) and col1 == "":
            continue
        if isinstance(col0, str) and "Sales Orders Outstanding" in col0:
            continue

        # Master Order Line (identified by populated Ordered Qty & Pending Qty)
        if pd.notna(col5) and pd.notna(col6):
            if current_order is not None:
                records.append(current_order)

            order_date = pd.to_datetime(col0, errors='coerce')
            due_date = pd.to_datetime(col7, errors='coerce') if pd.notna(col7) else pd.NaT
            overdue_match = re.search(r'(\d+)', col8)
            overdue_days = int(overdue_match.group(1)) if overdue_match else 0

            current_order = {
                "Order Date": order_date,
                "PO / Order Ref": col1,
                "SO Number": "",
                "Party Name": col3,
                "Item Name": str(col4).strip(),
                "Ordered Qty": float(col5),
                "Pending Qty": float(col6),
                "Due Date": due_date,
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

    if current_order is not None:
        records.append(current_order)

    # Flatten into Order-Level & Dispatch-Level DataFrames
    order_rows = []
    dispatch_rows = []

    for r in records:
        dispatches = sorted(r["Dispatches"], key=lambda x: x["date"]) if r["Dispatches"] else []
        dispatched_qty = sum(d["qty"] for d in dispatches)
        fill_pct = (dispatched_qty / r["Ordered Qty"] * 100) if r["Ordered Qty"] > 0 else 0.0

        first_disp_date = dispatches[0]["date"] if dispatches else pd.NaT
        last_disp_date = dispatches[-1]["date"] if dispatches else pd.NaT

        days_to_first_partial = (first_disp_date - r["Order Date"]).days if pd.notna(first_disp_date) and pd.notna(r["Order Date"]) else np.nan
        days_to_latest_dispatch = (last_disp_date - r["Order Date"]).days if pd.notna(last_disp_date) and pd.notna(r["Order Date"]) else np.nan

        if r["Pending Qty"] == 0:
            status = "Completed"
            days_to_complete = days_to_latest_dispatch
        elif dispatched_qty > 0:
            status = "Partially Delivered"
            days_to_complete = np.nan
        else:
            status = "Unfulfilled (Pending)"
            days_to_complete = np.nan

        party_lower = r["Party Name"].lower()
        account_tag = "PLA" if "pla " in party_lower or party_lower.startswith("pla") else ("PA" if "pa " in party_lower or party_lower.startswith("pa") else "Standard")

        order_rows.append({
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
                "On-Time vs Due Date": "On-Time" if (pd.notna(r["Due Date"]) and d["date"] <= r["Due Date"]) else "Late"
            })

    return pd.DataFrame(order_rows), pd.DataFrame(dispatch_rows)

# ------------------------------------------------
# Main UI
# ------------------------------------------------
st.title("📦 Sales Order Book & Delivery Lead Time Diagnostics")
st.write("Upload a Tally Sales Order Outstanding / Order Book export to track Party Accounts (PAs / PLAs), SKU-wise order books, due date schedules, and delivery durations.")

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
        
        parties = ["All Parties"] + sorted(df_orders["Party Name"].unique().tolist())
        selected_party = st.sidebar.selectbox("Party Name (PA / PLA)", parties)

        statuses = ["All Statuses"] + sorted(df_orders["Status"].unique().tolist())
        selected_status = st.sidebar.selectbox("Fulfillment Status", statuses)

        items = ["All Items"] + sorted(df_orders["Item Name"].unique().tolist())
        selected_item = st.sidebar.selectbox("Item / SKU", items)

        # Apply Filters
        filtered_orders = df_orders.copy()
        if selected_party != "All Parties":
            filtered_orders = filtered_orders[filtered_orders["Party Name"] == selected_party]
        if selected_status != "All Statuses":
            filtered_orders = filtered_orders[filtered_orders["Status"] == selected_status]
        if selected_item != "All Items":
            filtered_orders = filtered_orders[filtered_orders["Item Name"] == selected_item]

        filtered_dispatches = df_dispatches.copy()
        if not filtered_dispatches.empty:
            if selected_party != "All Parties":
                filtered_dispatches = filtered_dispatches[filtered_dispatches["Party Name"] == selected_party]
            if selected_item != "All Items":
                filtered_dispatches = filtered_dispatches[filtered_dispatches["Item Name"] == selected_item]
            if selected_status != "All Statuses":
                valid_sos = filtered_orders["SO Number"].unique()
                filtered_dispatches = filtered_dispatches[filtered_dispatches["SO Number"].isin(valid_sos)]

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
        k1.metric("Total Order Lines", total_order_lines)
        k2.metric("Unit Fill Rate", f"{round(overall_unit_fill, 1)}%", f"{int(total_dispatched_units):,} / {int(total_ordered_units):,} units")
        k3.metric("Avg Days to 1st Partial", f"{round(avg_days_first_partial, 1)} d" if pd.notna(avg_days_first_partial) else "N/A")
        k4.metric("Avg Days to Latest Dispatch", f"{round(avg_days_latest_disp, 1)} d" if pd.notna(avg_days_latest_disp) else "N/A")
        k5.metric("Avg Days to Complete", f"{round(avg_days_complete, 1)} d" if pd.notna(avg_days_complete) else "0 Completed")

        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Completed Orders", completed_count)
        s2.metric("Partially Delivered Orders", partial_count)
        s3.metric("Unfulfilled (0% Dispatched)", unfulfilled_count)
        s4.metric("Distinct SKUs in Book", filtered_orders["Item Name"].nunique())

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
        ).sort_values(by="Total_Pending_Qty", ascending=False)

        sku_summary["Fill Rate %"] = np.where(
            sku_summary["Total_Ordered_Qty"] > 0,
            np.round(sku_summary["Total_Dispatched_Qty"] / sku_summary["Total_Ordered_Qty"] * 100, 1),
            0.0
        )
        sku_summary["Avg_Days_to_1st_Partial"] = sku_summary["Avg_Days_to_1st_Partial"].round(1)
        sku_summary["Avg_Days_to_Complete"] = sku_summary["Avg_Days_to_Complete"].round(1)

        # Horizontal stacked bar chart of Dispatched vs Pending by SKU
        fig_sku = go.Figure()
        fig_sku.add_trace(go.Bar(
            y=sku_summary["Item Name"],
            x=sku_summary["Total_Dispatched_Qty"],
            name="Dispatched Qty",
            orientation="h",
            marker_color="#00cc96"
        ))
        fig_sku.add_trace(go.Bar(
            y=sku_summary["Item Name"],
            x=sku_summary["Total_Pending_Qty"],
            name="Pending Qty",
            orientation="h",
            marker_color="#3399ff"
        ))
        sku_height = max(550, len(sku_summary) * 30 + 180)
        fig_sku.update_layout(
            barmode="stack",
            title="Dispatched vs. Pending Quantity by SKU",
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
        # Section: Stacked Timeline Charts (PO Date & Due Date by SKU)
        # ------------------------------------------------
        st.subheader("Order Volume Timeline by SKU (Stacked Bar Charts)")
        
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
                "Timeline Axis:",
                ["PO / Order Date (with Due Dates Breakdown)", "Due Date Schedule"],
                horizontal=True,
                key="timeline_axis_choice"
            )

        # Consistent color palette for SKUs
        unique_skus = sorted(filtered_orders["Item Name"].unique().tolist())
        palette = (
            px.colors.qualitative.Plotly
            + px.colors.qualitative.Set2
            + px.colors.qualitative.Pastel
            + px.colors.qualitative.Bold
        )
        sku_color_map = {sku: palette[i % len(palette)] for i, sku in enumerate(unique_skus)}

        if date_axis_choice == "PO / Order Date (with Due Dates Breakdown)":
            # Stacked bar on PO Date, colored by SKU
            po_grouped = (
                filtered_orders.dropna(subset=["Order Date"])
                .groupby(["Order Date", "Item Name"], as_index=False)[qty_metric]
                .sum()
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

            fig_po.update_layout(
                barmode="stack",
                title=f"{qty_metric} Placed on Each PO / Order Date (Stacked by SKU)",
                xaxis_title="PO / Order Date",
                yaxis_title=qty_metric,
                xaxis=dict(type="category")
            )
            fig_po = style_plotly_fig(fig_po, height=680)
            st.plotly_chart(fig_po, use_container_width=True)

            # Companion view: Due Dates Breakdown for those orders
            st.markdown(f"**Orders Due by Delivery Due Date ({qty_metric} Stacked by SKU)**")
            due_grouped = (
                filtered_orders.dropna(subset=["Due Date"])
                .groupby(["Due Date", "Item Name"], as_index=False)[qty_metric]
                .sum()
            )
            due_grouped["Due_Date_Str"] = due_grouped["Due Date"].dt.strftime("%Y-%m-%d")

            fig_due = go.Figure()
            for sku in unique_skus:
                sub = due_grouped[due_grouped["Item Name"] == sku]
                if not sub.empty:
                    fig_due.add_trace(go.Bar(
                        x=sub["Due_Date_Str"],
                        y=sub[qty_metric],
                        name=sku,
                        marker_color=sku_color_map[sku],
                        hovertemplate=f"<b>SKU:</b> {sku}<br><b>Due Date:</b> %{{x}}<br><b>{qty_metric}:</b> %{{y:,.0f}}<extra></extra>"
                    ))

            fig_due.update_layout(
                barmode="stack",
                title=f"{qty_metric} Due on Each Party Due Date (Stacked by SKU)",
                xaxis_title="Party Due Date",
                yaxis_title=qty_metric,
                xaxis=dict(type="category")
            )
            fig_due = style_plotly_fig(fig_due, height=680)
            st.plotly_chart(fig_due, use_container_width=True)

        else:
            # Due Date Schedule primary view
            due_grouped = (
                filtered_orders.dropna(subset=["Due Date"])
                .groupby(["Due Date", "Item Name"], as_index=False)[qty_metric]
                .sum()
            )
            due_grouped["Due_Date_Str"] = due_grouped["Due Date"].dt.strftime("%Y-%m-%d")

            fig_due = go.Figure()
            for sku in unique_skus:
                sub = due_grouped[due_grouped["Item Name"] == sku]
                if not sub.empty:
                    fig_due.add_trace(go.Bar(
                        x=sub["Due_Date_Str"],
                        y=sub[qty_metric],
                        name=sku,
                        marker_color=sku_color_map[sku],
                        hovertemplate=f"<b>SKU:</b> {sku}<br><b>Due Date:</b> %{{x}}<br><b>{qty_metric}:</b> %{{y:,.0f}}<extra></extra>"
                    ))

            fig_due.update_layout(
                barmode="stack",
                title=f"{qty_metric} Due on Each Party Due Date (Stacked by SKU)",
                xaxis_title="Party Due Date",
                yaxis_title=qty_metric,
                xaxis=dict(type="category")
            )
            fig_due = style_plotly_fig(fig_due, height=680)
            st.plotly_chart(fig_due, use_container_width=True)

        # PO Date x Due Date Matrix Table
        with st.expander("View PO Date vs. Due Date Schedule Table by SKU"):
            sched_df = filtered_orders[[
                "Order Date", "Due Date", "PO / Order Ref", "SO Number",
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

        with col_chart1:
            st.markdown("**Order Status Breakdown**")
            status_counts = filtered_orders["Status"].value_counts().reset_index()
            status_counts.columns = ["Status", "Count"]
            fig_status = go.Figure(data=[
                go.Bar(
                    x=status_counts["Status"],
                    y=status_counts["Count"],
                    marker_color=["#ff6b6b" if s == "Unfulfilled (Pending)" else ("#ffa502" if s == "Partially Delivered" else "#00cc96") for s in status_counts["Status"]],
                    text=status_counts["Count"],
                    textposition="auto"
                )
            ])
            fig_status.update_layout(title="Order Lines by Fulfillment Status", xaxis_title="Status", yaxis_title="Order Lines")
            fig_status = style_plotly_fig(fig_status)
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
                fig_lt.update_layout(title="Days Taken for Partial Consignment Dispatches", xaxis_title="Days from Order Date", yaxis_title="Number of Dispatches")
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
            "🚚 Partial Consignment Tracker",
            "🧾 Dispatch Tranche Log (Invoices)",
            "🏢 Party Account (PA / PLA) Summary"
        ])

        with tab_all:
            st.markdown("Complete view of all extracted Sales Order lines, fulfillment percentages, and delivery durations.")
            display_orders = filtered_orders.copy()
            for dcol in ["Order Date", "Due Date", "First Dispatch Date", "Latest Dispatch Date"]:
                display_orders[dcol] = display_orders[dcol].dt.strftime("%Y-%m-%d").fillna("-")
            st.dataframe(display_orders, use_container_width=True, hide_index=True)

        with tab_partial:
            st.markdown("Orders that have received at least one partial dispatch, showing elapsed days from Order Date to 1st Dispatch and Latest Dispatch.")
            partial_df = filtered_orders[filtered_orders["Dispatch Count"] > 0].copy()
            if not partial_df.empty:
                for dcol in ["Order Date", "Due Date", "First Dispatch Date", "Latest Dispatch Date"]:
                    partial_df[dcol] = partial_df[dcol].dt.strftime("%Y-%m-%d").fillna("-")
                cols_partial = [
                    "SO Number", "PO / Order Ref", "Party Name", "Item Name",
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
                disp_show = filtered_dispatches.copy()
                for dcol in ["Order Date", "Due Date", "Dispatch Date"]:
                    disp_show[dcol] = disp_show[dcol].dt.strftime("%Y-%m-%d").fillna("-")
                st.dataframe(disp_show, use_container_width=True, hide_index=True)
            else:
                st.info("No dispatch tranches available for the selected filters.")

        with tab_parties:
            st.markdown("Aggregated performance across Party Accounts (including PLA Electro Appliances Pvt. Ltd. and all PAs).")
            party_summary = filtered_orders.groupby("Party Name", as_index=False).agg(
                Total_Orders=("SO Number", "count"),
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
            df_orders.to_excel(writer, index=False, sheet_name="Order_Level_Summary")
            if not df_dispatches.empty:
                df_dispatches.to_excel(writer, index=False, sheet_name="Dispatch_Tranches")

        st.download_button(
            label="📥 Download Parsed Order & Lead Time Report (.xlsx)",
            data=out_buffer.getvalue(),
            file_name="parsed_sales_order_lead_times.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

    except Exception as e:
        st.error(f"Error parsing Sales Order Book: {e}")
