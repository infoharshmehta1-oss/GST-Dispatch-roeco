import io
import os
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# Set page configuration
st.set_page_config(
    page_title="Sales vs Dispatch Reconciliation Portal",
    page_icon="⚖️",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom Styling (Lite Blue / Clean Corporate Theme)
st.markdown("""
    <style>
    .main {
        background-color: #F8FAFC;
    }
    .header-box {
        background: linear-gradient(135deg, #1E3A8A 0%, #3B82F6 100%);
        padding: 24px;
        border-radius: 12px;
        color: white;
        margin-bottom: 24px;
        box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1);
    }
    .header-title {
        font-size: 26px;
        font-weight: 700;
        margin-bottom: 6px;
    }
    .header-sub {
        font-size: 14px;
        opacity: 0.9;
    }
    .metric-card {
        background-color: #FFFFFF;
        border-radius: 10px;
        padding: 16px;
        border: 1px solid #E2E8F0;
        box-shadow: 0 1px 3px rgba(0,0,0,0.05);
        text-align: center;
    }
    .metric-val {
        font-size: 22px;
        font-weight: 700;
        color: #0F172A;
    }
    .metric-lbl {
        font-size: 12px;
        font-weight: 600;
        color: #64748B;
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }
    .badge-matched { background-color: #DCFCE7; color: #166534; padding: 4px 8px; border-radius: 4px; font-weight: 600; }
    .badge-transit { background-color: #FEF9C3; color: #854D0E; padding: 4px 8px; border-radius: 4px; font-weight: 600; }
    .badge-returned { background-color: #FEE2E2; color: #991B1B; padding: 4px 8px; border-radius: 4px; font-weight: 600; }
    </style>
""", unsafe_allow_html=True)

# ----------------- Helper Functions ----------------- #
def load_data(file_input):
    """Loads CSV or Excel file safely."""
    if isinstance(file_input, str):
        if file_input.endswith('.csv'):
            return pd.read_csv(file_input)
        else:
            return pd.read_excel(file_input)
    else:
        filename = file_input.name
        if filename.endswith('.csv'):
            return pd.read_csv(file_input)
        else:
            return pd.read_excel(file_input)

def find_column(df, candidates):
    """Finds best matching column name."""
    for col in candidates:
        for c in df.columns:
            if c.lower().strip() == col.lower().strip():
                return c
    return None

def perform_reconciliation(sales_df, dispatch_df, s_inv, d_inv, s_qty, d_qty, s_ewb, d_ewb, s_amt, d_status, s_date, d_date):
    s = sales_df.copy()
    d = dispatch_df.copy()

    # Standardize primary matching keys
    s['inv_match_key'] = s[s_inv].fillna('').astype(str).str.strip().str.upper()
    d['inv_match_key'] = d[d_inv].fillna('').astype(str).str.strip().str.upper()

    # Perform Outer Merge
    merged = pd.merge(s, d, on='inv_match_key', how='outer', suffixes=('_sales', '_dispatch'))

    # Reconcile Statuses
    def classify_status(row):
        in_sales = pd.notna(row.get(s_inv + '_sales')) if (s_inv + '_sales') in row else pd.notna(row.get(s_inv))
        in_disp = pd.notna(row.get(d_inv + '_dispatch')) if (d_inv + '_dispatch') in row else pd.notna(row.get(d_inv))

        if in_sales and not in_disp:
            return 'Missing in Dispatch'
        if not in_sales and in_disp:
            return 'Missing in Sales'

        # Check quantity discrepancy
        sq = row.get(s_qty)
        dq = row.get(d_qty)
        try:
            if pd.notna(sq) and pd.notna(dq) and round(float(sq), 2) != round(float(dq), 2):
                return 'Quantity Mismatch'
        except Exception:
            pass

        # Check logistics status
        st_val = str(row.get(d_status, '')).strip().lower()
        if 'return' in st_val:
            return 'Returned / Rejected'
        elif 'transit' in st_val:
            return 'In Transit'
        elif 'deliver' in st_val:
            return 'Delivered & Matched'
        else:
            return 'Dispatched'

    merged['Reconciliation_Status'] = merged.apply(classify_status, axis=1)

    # Quantity Variance
    sq_col = s_qty if s_qty in merged.columns else (s_qty + '_sales')
    dq_col = d_qty if d_qty in merged.columns else (d_qty + '_dispatch')
    
    if sq_col in merged.columns and dq_col in merged.columns:
        merged['Qty_Difference'] = merged[sq_col].fillna(0) - merged[dq_col].fillna(0)
    else:
        merged['Qty_Difference'] = 0

    # E-Way Bill Reconciliation
    sewb_col = s_ewb if s_ewb in merged.columns else (s_ewb + '_sales')
    dewb_col = d_ewb if d_ewb in merged.columns else (d_ewb + '_dispatch')

    if sewb_col in merged.columns and dewb_col in merged.columns:
        s_ewb_clean = merged[sewb_col].fillna('').astype(str).str.strip().str.upper()
        d_ewb_clean = merged[dewb_col].fillna('').astype(str).str.strip().str.upper()
        merged['EWB_Match'] = np.where(
            (s_ewb_clean != '') & (s_ewb_clean == d_ewb_clean), 'Matched',
            np.where((s_ewb_clean == '') & (d_ewb_clean == ''), 'No EWB Required/Blank', 'Mismatch / Missing')
        )
    else:
        merged['EWB_Match'] = 'N/A'

    # Date Turnaround (Dispatch Date vs Invoice Date)
    sdate_col = s_date if s_date in merged.columns else (s_date + '_sales')
    ddate_col = d_date if d_date in merged.columns else (d_date + '_dispatch')

    if sdate_col in merged.columns and ddate_col in merged.columns:
        inv_dt = pd.to_datetime(merged[sdate_col], errors='coerce')
        disp_dt = pd.to_datetime(merged[ddate_col], errors='coerce')
        merged['Days_to_Dispatch'] = (disp_dt - inv_dt).dt.days
    else:
        merged['Days_to_Dispatch'] = np.nan

    return merged

def export_to_excel(rec_df, summary_stats):
    """Generates formatted multi-sheet Excel file in memory."""
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        pd.DataFrame([summary_stats]).to_excel(writer, sheet_name='Summary_KPIs', index=False)
        rec_df.to_excel(writer, sheet_name='Full_Reconciliation', index=False)
        
        exceptions = rec_df[rec_df['Reconciliation_Status'].isin(['Returned / Rejected', 'Quantity Mismatch', 'Missing in Dispatch', 'Missing in Sales'])]
        exceptions.to_excel(writer, sheet_name='Exceptions_Audit', index=False)

        returned = rec_df[rec_df['Reconciliation_Status'] == 'Returned / Rejected']
        returned.to_excel(writer, sheet_name='Returned_Orders', index=False)

    output.seek(0)
    return output

# ----------------- App Layout & Sidebar ----------------- #
st.markdown("""
    <div class="header-box">
        <div class="header-title">⚖️ Sales vs. Dispatch Register Reconciliation Engine</div>
        <div class="header-sub">Automated audit system to detect billing gaps, e-way bill mismatches, delivery bottlenecks, and sales returns.</div>
    </div>
""", unsafe_allow_html=True)

with st.sidebar:
    st.header("📂 Data Source Configuration")
    
    # Check if local files exist
    local_sales_exists = os.path.exists("02_sales_register.csv")
    local_dispatch_exists = os.path.exists("03_dispatch_register.csv")

    sales_file = st.file_uploader("Upload Sales Register (CSV/XLSX)", type=['csv', 'xlsx'])
    dispatch_file = st.file_uploader("Upload Dispatch Register (CSV/XLSX)", type=['csv', 'xlsx'])

    if sales_file is None and local_sales_exists:
        sales_file = "02_sales_register.csv"
        st.info("💡 Auto-loaded local: `02_sales_register.csv`")

    if dispatch_file is None and local_dispatch_exists:
        dispatch_file = "03_dispatch_register.csv"
        st.info("💡 Auto-loaded local: `03_dispatch_register.csv`")

# ----------------- Main Execution ----------------- #
if sales_file is not None and dispatch_file is not None:
    try:
        sales_df = load_data(sales_file)
        dispatch_df = load_data(dispatch_file)

        # Automatic column detection with sidebar overrides
        with st.sidebar:
            st.divider()
            st.subheader("⚙️ Field Mapping")
            
            s_inv = st.selectbox("Sales Invoice No.", sales_df.columns, index=sales_df.columns.get_loc(find_column(sales_df, ['invoice_number', 'invoice_no', 'bill_no']) or sales_df.columns[0]))
            d_inv = st.selectbox("Dispatch Invoice No.", dispatch_df.columns, index=dispatch_df.columns.get_loc(find_column(dispatch_df, ['invoice_number', 'invoice_no', 'bill_no']) or dispatch_df.columns[0]))
            
            s_qty = st.selectbox("Sales Quantity", sales_df.columns, index=sales_df.columns.get_loc(find_column(sales_df, ['quantity', 'qty', 'billed_qty']) or sales_df.columns[0]))
            d_qty = st.selectbox("Dispatch Quantity", dispatch_df.columns, index=dispatch_df.columns.get_loc(find_column(dispatch_df, ['dispatch_quantity', 'dispatch_qty', 'quantity', 'qty']) or dispatch_df.columns[0]))
            
            s_ewb = st.selectbox("Sales E-Way Bill", sales_df.columns, index=sales_df.columns.get_loc(find_column(sales_df, ['eway_bill_number', 'ewb_number', 'ewb_no']) or sales_df.columns[0]))
            d_ewb = st.selectbox("Dispatch E-Way Bill", dispatch_df.columns, index=dispatch_df.columns.get_loc(find_column(dispatch_df, ['eway_bill_number', 'ewb_number', 'ewb_no']) or dispatch_df.columns[0]))
            
            s_amt = st.selectbox("Total Invoice Amount", sales_df.columns, index=sales_df.columns.get_loc(find_column(sales_df, ['total_invoice_amount', 'invoice_amount', 'total_amount', 'base_amount']) or sales_df.columns[0]))
            d_status = st.selectbox("Delivery Status", dispatch_df.columns, index=dispatch_df.columns.get_loc(find_column(dispatch_df, ['delivery_status', 'status', 'dispatch_status']) or dispatch_df.columns[0]))
            
            s_date = st.selectbox("Invoice Date", sales_df.columns, index=sales_df.columns.get_loc(find_column(sales_df, ['invoice_date', 'bill_date', 'date']) or sales_df.columns[0]))
            d_date = st.selectbox("Dispatch Date", dispatch_df.columns, index=dispatch_df.columns.get_loc(find_column(dispatch_df, ['dispatch_date', 'shipping_date', 'date']) or dispatch_df.columns[0]))

        # Run Reconciliation
        rec_df = perform_reconciliation(sales_df, dispatch_df, s_inv, d_inv, s_qty, d_qty, s_ewb, d_ewb, s_amt, d_status, s_date, d_date)

        # ----------------- KPI Cards ----------------- #
        total_sales_invoices = len(sales_df)
        total_dispatch_records = len(dispatch_df)
        total_sales_val = sales_df[s_amt].sum() if s_amt in sales_df.columns else 0
        
        amt_col = s_amt if s_amt in rec_df.columns else (s_amt + '_sales')
        
        delivered_count = (rec_df['Reconciliation_Status'] == 'Delivered & Matched').sum()
        in_transit_count = (rec_df['Reconciliation_Status'] == 'In Transit').sum()
        returned_count = (rec_df['Reconciliation_Status'] == 'Returned / Rejected').sum()
        qty_mismatch_count = (rec_df['Reconciliation_Status'] == 'Quantity Mismatch').sum()
        missing_in_disp = (rec_df['Reconciliation_Status'] == 'Missing in Dispatch').sum()
        missing_in_sales = (rec_df['Reconciliation_Status'] == 'Missing in Sales').sum()

        returned_val = rec_df[rec_df['Reconciliation_Status'] == 'Returned / Rejected'][amt_col].sum() if amt_col in rec_df.columns else 0

        col1, col2, col3, col4, col5, col6 = st.columns(6)
        with col1:
            st.markdown(f"<div class='metric-card'><div class='metric-lbl'>Total Sales Invoices</div><div class='metric-val'>{total_sales_invoices:,}</div></div>", unsafe_allow_html=True)
        with col2:
            st.markdown(f"<div class='metric-card'><div class='metric-lbl'>Total Dispatches</div><div class='metric-val'>{total_dispatch_records:,}</div></div>", unsafe_allow_html=True)
        with col3:
            st.markdown(f"<div class='metric-card'><div class='metric-lbl'>Delivered & Matched</div><div class='metric-val' style='color:#16A34A;'>{delivered_count:,}</div></div>", unsafe_allow_html=True)
        with col4:
            st.markdown(f"<div class='metric-card'><div class='metric-lbl'>In Transit</div><div class='metric-val' style='color:#CA8A04;'>{in_transit_count:,}</div></div>", unsafe_allow_html=True)
        with col5:
            st.markdown(f"<div class='metric-card'><div class='metric-lbl'>Returned / Risk</div><div class='metric-val' style='color:#DC2626;'>{returned_count:,}</div></div>", unsafe_allow_html=True)
        with col6:
            st.markdown(f"<div class='metric-card'><div class='metric-lbl'>Returned Value</div><div class='metric-val' style='color:#DC2626;'>₹{returned_val/1e7:,.2f} Cr</div></div>", unsafe_allow_html=True)

        st.markdown("<br>", unsafe_allow_html=True)

        # ----------------- Tabs Navigation ----------------- #
        tab1, tab2, tab3, tab4 = st.tabs([
            "📊 Executive Dashboard", 
            "⚠️ Exceptions & Action Items", 
            "📋 Master Consolidated Register", 
            "🚚 Logistics & Transporters"
        ])

        with tab1:
            c1, c2 = st.columns([1, 1])
            with c1:
                status_counts = rec_df['Reconciliation_Status'].value_counts().reset_index()
                status_counts.columns = ['Status', 'Count']
                fig_status = px.pie(
                    status_counts, values='Count', names='Status',
                    title="<b>Reconciliation & Delivery Status Distribution</b>",
                    color='Status',
                    color_discrete_map={
                        'Delivered & Matched': '#10B981',
                        'In Transit': '#F59E0B',
                        'Returned / Rejected': '#EF4444',
                        'Quantity Mismatch': '#8B5CF6',
                        'Missing in Dispatch': '#EC4899',
                        'Missing in Sales': '#6366F1'
                    },
                    hole=0.45
                )
                fig_status.update_layout(margin=dict(t=50, b=20, l=20, r=20))
                st.plotly_chart(fig_status, use_container_width=True)

            with c2:
                if amt_col in rec_df.columns:
                    val_by_status = rec_df.groupby('Reconciliation_Status')[amt_col].sum().reset_index()
                    val_by_status.columns = ['Status', 'Total Value (₹)']
                    fig_val = px.bar(
                        val_by_status, x='Status', y='Total Value (₹)',
                        title="<b>Total Invoice Value by Status (₹)</b>",
                        color='Status',
                        text_auto='.2s'
                    )
                    fig_val.update_layout(margin=dict(t=50, b=20, l=20, r=20), showlegend=False)
                    st.plotly_chart(fig_val, use_container_width=True)

            # E-way bill check bar
            st.divider()
            ewb_counts = rec_df['EWB_Match'].value_counts().reset_index()
            ewb_counts.columns = ['E-Way Bill Status', 'Invoice Count']
            st.subheader("📌 E-Way Bill Cross-Verification")
            st.dataframe(ewb_counts, use_container_width=True, hide_index=True)

        with tab2:
            st.subheader("⚠️ Exceptions & Action Items (Audit Trail)")
            st.write("Review all returned dispatches, missing entries, and discrepancies requiring accounting adjustment or credit notes.")

            exc_filter = st.selectbox(
                "Filter Discrepancy Category:",
                ["All Exceptions", "Returned / Rejected", "In Transit", "Quantity Mismatch", "Missing in Dispatch", "Missing in Sales", "E-Way Bill Mismatches"]
            )

            if exc_filter == "All Exceptions":
                exc_df = rec_df[rec_df['Reconciliation_Status'].isin(['Returned / Rejected', 'Quantity Mismatch', 'Missing in Dispatch', 'Missing in Sales'])]
            elif exc_filter == "E-Way Bill Mismatches":
                exc_df = rec_df[rec_df['EWB_Match'] == 'Mismatch / Missing']
            else:
                exc_df = rec_df[rec_df['Reconciliation_Status'] == exc_filter]

            st.metric("Total Exceptions in Selected View", f"{len(exc_df):,} records")
            st.dataframe(exc_df, use_container_width=True, height=450)

        with tab3:
            st.subheader("📋 Consolidated Master Reconciliation Register")
            
            # Interactive Filter Row
            f_col1, f_col2 = st.columns([2, 1])
            with f_col1:
                search_query = st.text_input("🔍 Search by Invoice Number, Customer Name, or LR Number:")
            with f_col2:
                selected_status = st.multiselect(
                    "Filter by Status:", 
                    options=rec_df['Reconciliation_Status'].unique().tolist(),
                    default=rec_df['Reconciliation_Status'].unique().tolist()
                )

            filtered_master = rec_df[rec_df['Reconciliation_Status'].isin(selected_status)]

            if search_query:
                mask = filtered_master.astype(str).apply(lambda row: row.str.contains(search_query, case=False, na=False).any(), axis=1)
                filtered_master = filtered_master[mask]

            st.write(f"Showing **{len(filtered_master):,}** of **{len(rec_df):,}** entries")
            st.dataframe(filtered_master, use_container_width=True, height=500)

        with tab4:
            st.subheader("🚚 Transporter & Dispatch Performance")
            
            trans_col = find_column(rec_df, ['transporter', 'transporter_name', 'carrier'])
            if trans_col and trans_col in rec_df.columns:
                trans_summary = rec_df.groupby([trans_col, 'Reconciliation_Status']).size().unstack(fill_value=0).reset_index()
                st.write("**Transporter-wise Delivery Breakdown:**")
                st.dataframe(trans_summary, use_container_width=True, hide_index=True)
                
                # Plot transporter return rates
                if 'Returned / Rejected' in trans_summary.columns:
                    fig_trans = px.bar(
                        trans_summary, x=trans_col, y=['Delivered & Matched', 'In Transit', 'Returned / Rejected'],
                        title="<b>Logistics Performance by Transporter</b>",
                        barmode='stack'
                    )
                    st.plotly_chart(fig_trans, use_container_width=True)
            else:
                st.info("No transporter column found in the dispatch dataset.")

        # ----------------- Export Section ----------------- #
        st.divider()
        st.subheader("📥 Export Reports")
        
        summary_stats = {
            "Total Sales Invoices": total_sales_invoices,
            "Total Dispatches": total_dispatch_records,
            "Delivered & Matched": delivered_count,
            "In Transit": in_transit_count,
            "Returned Orders": returned_count,
            "Returned Value (INR)": returned_val,
            "Quantity Discrepancies": qty_mismatch_count,
            "Missing in Dispatch": missing_in_disp,
            "Missing in Sales": missing_in_sales
        }

        excel_data = export_to_excel(rec_df, summary_stats)
        
        c_exp1, c_exp2 = st.columns(2)
        with c_exp1:
            st.download_button(
                label="📊 Download Full Multi-Sheet Reconciliation Excel (.xlsx)",
                data=excel_data,
                file_name="Sales_vs_Dispatch_Reconciliation_Report.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True
            )
        with c_exp2:
            csv_data = rec_df.to_csv(index=False).encode('utf-8')
            st.download_button(
                label="📄 Download Master Consolidated CSV (.csv)",
                data=csv_data,
                file_name="Reconciliation_Master_Data.csv",
                mime="text/csv",
                use_container_width=True
            )

    except Exception as e:
        st.error(f"Error during reconciliation process: {str(e)}")
        st.exception(e)
else:
    st.info("👉 Please upload both **Sales Register** and **Dispatch Register** files from the sidebar, or place `02_sales_register.csv` and `03_dispatch_register.csv` in the app directory.")