"""
JUSTICE-RX: Streamlit Dashboard v3.0
======================================
Operational court decision-support system for Indian court administrators.

Navigation:
  Operational: Overview, Cases, Resources
  Technical:   Model Metrics, Court Health, Case Prediction, Resource Optimizer,
               Batch Analysis, Survival Curves, Explainability, Court Comparison
"""

import streamlit as st
import streamlit.components.v1 as components
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
import base64
import json
import sys
from hashlib import pbkdf2_hmac, sha256
from hmac import compare_digest
from html import escape
from pathlib import Path
from datetime import date
from math import isfinite

# ── Project paths ───────────────────────────────────────────
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from src.case_store import list_cases, register_case, get_case, update_case_forecast
from src.prediction import explain_delay, predict_case, ForecastResult, MODEL_VERSION
from src.resource_allocation import allocate_resources
from src.resource_store import (
    list_resources, reset_demo_courts, set_resource_counts, RESOURCE_LABELS, close_case,
)
from src.dashboard.operational_extensions import render_case_extensions, render_overview, render_scheduler, render_prediction_panel, render_case_workspace, render_document
from src.demo_filing import create_sample_filing
from src.pdf_extractor import validate_pdf, extract_pages, extract_fields, ocr_available

PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"


# ── Page config ─────────────────────────────────────────────
st.set_page_config(
    page_title="JUSTICE-RX",
    layout="wide",
    initial_sidebar_state="expanded"
)

workspace = components.declare_component("justice_workspace", path=str(PROJECT_ROOT / "frontend" / "dist"))

st.markdown("""
<style>
    :root {--ink:#172F3C;--teal:#14575B;--paper:#F6F6F2;--line:#D7DEDA}
    [data-testid="stAppViewContainer"],[data-testid="stApp"] {background:var(--paper);color:var(--ink)}
    .stApp,.stApp :is(h1,h2,h3,p,label,button,input,select,table) {font-family:"Segoe UI",Arial,sans-serif}
    .block-container {max-width:1400px;padding-top:3.6rem}
    section[data-testid="stSidebar"] {background:var(--ink);color:white}
    section[data-testid="stSidebar"] :is(p,label,summary,small) {color:white!important}
    section[data-testid="stSidebar"] button p {color:var(--ink)!important}
    section[data-testid="stSidebar"] [role="radiogroup"] label {padding:7px 12px;border-radius:7px}
    section[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {background:var(--teal);box-shadow:inset 3px 0 #aacac8}
    [data-testid="stSelectbox"] [data-baseweb="select"]>div {border-color:#7b999b;color:var(--teal)}
    .stApp button[kind^="primary"] {background:var(--teal);border-color:var(--teal);color:white}
    .stApp button[kind^="primary"]:hover {background:#10484b;color:white}
    .stApp button:focus-visible {outline:3px solid #466B91;outline-offset:2px}
    .stTabs [role="tab"][aria-selected="true"] {color:var(--teal);font-weight:700}
    .stTabs [data-baseweb="tab-highlight"] {background:var(--teal)}
    .page-header,.record-title {font-size:1.8rem;font-weight:680;line-height:1.2;color:var(--ink)}
    .record-title,.record-type {overflow-wrap:anywhere}
    .record-type {font-size:1.15rem;font-weight:550}
    .section-header {font-size:1.2rem;font-weight:650;padding:8px 0;border-bottom:1px solid var(--line)}
    .page-desc,.empty-hint {color:#526169}
    .divider {border-bottom:1px solid var(--line);margin:4px 0}
    .empty-state,.case-row,[data-testid="stForm"] {background:#fff;border:1px solid var(--line);border-radius:10px;padding:14px}
    .blocked-row {background:#FFF1D6;color:#865400}
    .stage-badge,.resource-type-badge {display:inline-block;background:#eaf0f4;color:#354f62;border-radius:5px;padding:2px 7px;font-size:.8rem;font-weight:600}
    .empty-text {font-weight:650}.empty-icon:empty {display:none}
    .filing-steps {
        display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;
        list-style:none;padding:0!important;margin:4px 0 12px!important;
    }
    .filing-steps li {
        display:flex;align-items:center;gap:10px;margin:0;padding:12px;
        border:1px solid var(--line);border-radius:12px;background:#fff;color:#465a64;
        font-size:.9rem;font-weight:600;
    }
    .filing-steps b {
        display:grid;place-items:center;flex:0 0 28px;height:28px;border-radius:50%;
        background:#edf2f0;color:#355658;font-size:.82rem;
    }
    .filing-steps [aria-current] {background:#e1f0eb;border-color:#739c91;color:#12484c}
    .filing-steps [aria-current] b {background:#14575b;color:#fff}
    .filing-steps .step-done b {background:#daeee4;color:#216343}
    .st-key-filing_intake {
        background:#fff;border:1px solid var(--line);border-radius:16px;
        padding:clamp(14px,2vw,26px);box-shadow:0 5px 18px #172f3c0b;
    }
    .intake-heading {display:flex;align-items:center;gap:14px}
    .intake-heading h2 {margin:0;padding:0;font-size:clamp(1.25rem,2vw,1.65rem)}
    .intake-heading p {margin:3px 0 0;color:#465a64;font-size:.93rem}
    .intake-pdf {
        display:grid;place-items:center;flex:0 0 46px;height:52px;border-radius:9px;
        background:#14575b;color:#fff;font-size:.72rem;font-weight:750;letter-spacing:.06em;
    }
    .st-key-filing_intake [data-testid="stFileUploaderDropzone"] {
        min-height:116px;padding:16px;background:#f1f8f5;
        border:1px dashed #6c9790;border-radius:12px;
    }
    .st-key-filing_intake [data-testid="stFileUploaderDropzone"]:is(:hover,:focus-within) {
        background:#e4f3ed;border-color:#14575b;
    }
    .st-key-filing_intake [data-testid="stFileUploaderDropzone"] button {
        background:#14575b;color:#fff;border-color:#14575b;font-weight:650;
    }
    .st-key-filing_intake [data-testid="stFileUploaderDropzone"] button:hover {background:#103f42}
    .st-key-filing_intake [data-testid="stFileUploaderDropzone"] button:focus-visible {
        outline:2px solid #14575b;outline-offset:3px;
    }
    .intake-options {
        padding:14px;background:#f6f6f2;border-radius:12px;border:1px solid var(--line);
    }
    .intake-options h3 {margin:0;padding:0;font-size:1rem}
    @media (max-width:600px) {
        .filing-steps {gap:5px}
        .filing-steps li {flex-direction:column;text-align:center;padding:8px 3px;font-size:.78rem}
    }
.court-banner{background-color:#172F3C;background-size:cover;background-position:center;border-radius:14px;padding:28px clamp(18px,3vw,42px)}
.court-banner h1{color:#fff;margin:0;padding:0;font-size:clamp(1.8rem,3vw,2.6rem)}
.record-title{font-size:clamp(1.6rem,3vw,2.3rem);margin-bottom:3px}
[data-testid="stMain"] [data-testid="stCaptionContainer"] p,.page-desc,.empty-hint{color:#465A64}
[data-testid="stMain"] [data-testid="stMetricValue"]{color:#466B91}
.court-banner{position:relative;overflow:hidden;isolation:isolate;border-radius:18px 18px 6px 6px;min-height:145px;display:flex;align-items:flex-end;border-bottom:4px solid #bc9a66;box-shadow:0 7px 24px #142e3417}
.court-banner h1,.record-title{font-family:Georgia,serif;font-weight:500;letter-spacing:-.045em}
.court-banner h1{font-size:clamp(2.5rem,5vw,4.3rem);line-height:1.05}
section[data-testid="stSidebar"]{background:#102f35;border-right:5px solid #bfa477}
section[data-testid="stSidebar"] [role="radiogroup"] label{margin:3px 0;padding:10px 15px}
[data-testid="stMain"] [data-testid="stMetric"]{background:#fff;border:1px solid #cedbd6;border-top:3px solid #26716b;border-radius:12px;padding:14px 18px}
[data-testid="stMain"] [data-testid="stExpander"]{background:#fff;border-radius:12px}
.record-title{font-size:clamp(2.1rem,4vw,3.3rem);color:#143d41}
@media(max-width:640px){.court-banner{min-height:100px;padding:17px}}
    .resource-card {
        background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px;
    }
    .resource-card h3 {font-size:1rem;margin:0;padding:0}
    .resource-card p {margin:8px 0;color:#465a64}
    .resource-card strong {font-size:1.35rem;color:var(--teal)}
    .resource-card progress {display:block;width:100%;height:9px;accent-color:var(--teal)}

    /* Workspace visual system: restrained navy, warm white and teal. */
    :root {--ink:#142d3b;--teal:#236b65;--paper:#f4f6f5;--line:#dce5e2}
    .block-container {max-width:1480px;padding:2.8rem clamp(1rem,3vw,3rem) 4rem}
    [data-testid="stMain"] h2 {font-size:1.32rem;letter-spacing:-.025em;font-weight:700}
    [data-testid="stMain"] h3 {letter-spacing:-.02em}
    section[data-testid="stSidebar"] {background:#142d3b;border-right:1px solid #294450}
    section[data-testid="stSidebar"] [role="radiogroup"] label {padding:12px 14px;margin:4px 0;border-radius:9px;transition:background .16s}
    section[data-testid="stSidebar"] [role="radiogroup"] label:hover {background:#244653}
    section[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {background:#245b59;box-shadow:inset 3px 0 #b7d7c7}
    .court-banner {min-height:116px;border-radius:16px;border-bottom:0;align-items:center;box-shadow:0 8px 24px #142d3b12}
    .court-banner h1 {font-family:"Segoe UI",Arial,sans-serif;font-size:clamp(1.8rem,4vw,3rem);font-weight:650;letter-spacing:-.045em}
    .court-banner .eyebrow {font-size:.72rem;font-weight:650;letter-spacing:.15em;color:#d1e5df;margin-bottom:8px}
    .record-title {font-family:"Segoe UI",Arial,sans-serif;font-weight:700;font-size:clamp(1.6rem,3vw,2.4rem)}
    [data-testid="stMain"] [data-testid="stMetric"] {height:100%;min-height:108px;background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px 18px;box-shadow:0 3px 10px #142d3b06}
    [data-testid="stMain"] [data-testid="stMetricLabel"] p {font-size:.81rem;color:#526871;font-weight:600}
    [data-testid="stMain"] [data-testid="stMetricValue"] {font-size:clamp(1.35rem,2.8vw,2rem);font-weight:700;color:#142d3b;letter-spacing:-.045em}
    [data-testid="stMain"] [data-testid="stPlotlyChart"] {background:#fff;border:1px solid var(--line);border-radius:14px;padding:10px;overflow:hidden}
    [data-testid="stMain"] [data-testid="stDataFrame"] {border-radius:12px;overflow:hidden;border:1px solid var(--line)}
    [data-testid="stMain"] [data-testid="stExpander"],[data-testid="stMain"] [data-testid="stVerticalBlockBorderWrapper"] {border-radius:14px}
    .stApp button {border-radius:9px;font-weight:600;transition:background .15s,border-color .15s}
    .stTabs [role="tab"] {padding:10px 14px;font-weight:600}
    .case-row {padding:16px;border-radius:12px;border-left:3px solid #87b0a5}
    .case-row:hover {border-color:#93b6ad;background:#fbfdfc}
    .stage-badge,.resource-type-badge {border-radius:6px;font-size:.72rem;padding:4px 8px}
    .empty-state {padding:24px}
    @media(max-width:700px){.block-container{padding:2rem 1rem 3rem}.court-banner{min-height:100px;padding:20px}.stTabs [role="tab"]{padding:8px}.filing-steps li{font-size:.72rem}}


/* Intelligence command center */
:root {--ink:#e3edf6;--teal:#57c4bb;--paper:#101a29;--line:#304155}
[data-testid="stAppViewContainer"],[data-testid="stApp"],[data-testid="stHeader"] {background:var(--paper);color:var(--ink)}
[data-testid="stMain"] :is(h1,h2,h3,p,label),.record-title,.record-type,.section-header {color:var(--ink)}
[data-testid="stMain"] [data-testid="stCaptionContainer"] p,.page-desc,.empty-hint {color:#a9bdce}
section[data-testid="stSidebar"] {background:#0b1421;border-right:1px solid #304155}
.court-banner {background-color:#172a40;border:1px solid #38506a;min-height:112px}
.court-banner .eyebrow {color:#90d7d1}
[data-testid="stMain"] [data-testid="stMetric"],[data-testid="stMain"] [data-testid="stPlotlyChart"],[data-testid="stMain"] [data-testid="stExpander"],.case-row,.empty-state,.resource-card,.st-key-filing_intake,.intake-options,[data-testid="stForm"] {background:#182639;border:1px solid #304155;box-shadow:none}
[data-testid="stMain"] [data-testid="stMetricValue"] {color:#e3edf6}
[data-testid="stMain"] [data-testid="stMetricLabel"] p,.resource-card p,.intake-heading p {color:#a9bdce}
.case-row:hover {background:#22354a;border-color:#57c4bb}
.stage-badge,.resource-type-badge {background:#263d52;color:#c2e0ed}
.stApp button[kind^="primary"] {background:#23857f;border-color:#23857f;color:#fff}
.filing-steps li {background:#182639;color:#b4c9da;border-color:#304155}
.filing-steps [aria-current] {background:#214346;color:#d5f4ef}
.st-key-filing_intake [data-testid="stFileUploaderDropzone"] {background:#142e37;border-color:#4f958f}
.st-key-filing_intake [data-testid="stFileUploaderDropzone"]:is(:hover,:focus-within) {background:#1b3c45}
.jrx-skeleton {display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:12px 0}
.jrx-skeleton span {height:86px;border-radius:12px;background:linear-gradient(100deg,#182639 30%,#304155 50%,#182639 70%);background-size:220% 100%;animation:jrxload 1.4s infinite}
@keyframes jrxload {to {background-position:-220% 0}}
@media(prefers-reduced-motion:reduce){.jrx-skeleton span{animation:none}}
@media(max-width:640px){.jrx-skeleton{grid-template-columns:1fr}}

</style>
""", unsafe_allow_html=True)


# ============================================================
# Single administrator account for the faculty demo.
def authenticate():
    username = st.session_state["login_name"]
    password = st.session_state.pop("login_password", "")
    digest = pbkdf2_hmac("sha256", password.encode(), bytes.fromhex("db6c26c656955a2110d8e32c859cdb28"), 600000)
    accepted = compare_digest(digest, bytes.fromhex("a636092dcb9dbe50b732ce402436236b6845ee9f393ff95e8de1590038487761")) and username == "administrator1"
    st.session_state["authenticated"] = accepted
    st.session_state["login_failed"] = not accepted


if not st.session_state.get("authenticated"):
    with st.container(width=420):
        st.title("JUSTICE-RX")
        with st.form("administrator_login"):
            st.subheader("Administrator sign-in")
            st.text_input("Username", key="login_name", autocomplete="username")
            st.text_input("Password", type="password", key="login_password", autocomplete="current-password")
            st.form_submit_button("Sign in", type="primary", on_click=authenticate)
        if st.session_state.get("login_failed"):
            st.error("Incorrect username or password.")
    st.stop()

st.sidebar.button("Sign out", on_click=st.session_state.clear)

# DATA & MODEL LOADERS
# ============================================================
@st.cache_data
def load_court_hierarchy():
    p = PROCESSED_DIR / "court_hierarchy.json"
    if p.exists():
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {"states": {}, "districts": {}, "courts": {}}

@st.cache_data
def load_court_stats():
    p = PROCESSED_DIR / "court_stats.parquet"
    return pd.read_parquet(p) if p.exists() else pd.DataFrame()

@st.cache_data
def load_type_lookup():
    p = PROCESSED_DIR / "type_name_lookup.json"
    if p.exists():
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}



# ============================================================
# SHARED: COURT SELECTOR WIDGET
# ============================================================
@st.cache_data
def court_case_type_labels(state_code, dist_code, court_no):
    path = PROCESSED_DIR / "court_type_stats.parquet"
    if not path.exists():
        return {}
    rows = pd.read_parquet(path, filters=[
        ("state_code", "=", int(state_code)),
        ("dist_code", "=", int(dist_code)),
        ("court_no", "=", int(court_no)),
    ], columns=["type_name", "type_name_s"])
    return {str(float(code)): name for code, name in rows.itertuples(index=False, name=None)
            if isinstance(name, str) and name.strip()}


PUNE_COURTS = {"Civil Court Pune (#02)": 2, "District and Sessions Court Pune (#01)": 1}


def court_selector(key_prefix):
    """Select one of the two Pune courts used by the prototype."""

    key = f"{key_prefix}_court"
    previous = st.session_state.get("prototype_court")
    if st.session_state.get(key) not in PUNE_COURTS and previous in PUNE_COURTS:
        st.session_state[key] = previous
    label = st.selectbox("Court", list(PUNE_COURTS), key=key)
    st.session_state["prototype_court"] = label
    st.caption("Pune, Maharashtra")
    return 1, 25, str(PUNE_COURTS[label])


def get_court_data(state_code, dist_code, court_no):
    """Get stats for selected court (or aggregate for district)."""
    cs = load_court_stats()
    if cs.empty:
        return None
    mask = (cs["state_code"] == state_code) & (cs["dist_code"] == dist_code)
    if court_no != "__ALL__":
        mask = mask & (cs["court_no"] == int(court_no))
    result = cs[mask]
    if result.empty:
        return None
    if court_no == "__ALL__":
        return pd.DataFrame([{
            "state_code": state_code, "dist_code": dist_code, "court_no": -1,
            "total_cases": result["total_cases"].sum(),
            "resolved_count": result["resolved_count"].sum(),
            "pending_count": result["pending_count"].sum(),
            "delayed_count": result["delayed_count"].sum(),
            "delay_rate": result["delayed_count"].sum() / max(result["resolved_count"].sum(), 1),
            "avg_duration_months": (result["avg_duration_months"] * result["resolved_count"]).sum() / max(result["resolved_count"].sum(), 1),
            "median_duration_months": result["median_duration_months"].median(),
            "avg_monthly_filings": result["avg_monthly_filings"].sum(),
            "clearance_ratio": result["clearance_ratio"].mean(),
            "pending_load": result["pending_load"].mean(),
            "court_mean_duration": (result["court_mean_duration"] * result["resolved_count"]).sum() / max(result["resolved_count"].sum(), 1),
            "court_median_duration": result["court_median_duration"].median(),
        }]).iloc[0]
    return result.iloc[0]


# ============================================================
# HELPER: render case detail + forecast
# ============================================================
@st.cache_data
def filing_forecast(court, case_type, filed, model_version):
    return predict_case(court[0], court[1], int(court[2]), case_type, filed)


def case_forecast(case_data, court):
    stored = case_data.get("forecast_json")
    closed = case_data["stage"] == "disposed"
    if stored and (closed or case_data.get("forecast_model_version") == MODEL_VERSION):
        try:
            return ForecastResult.from_json(stored)
        except (ValueError, TypeError):
            pass
    if closed:
        return None
    forecast = filing_forecast(court, case_data["case_type"], date.fromisoformat(case_data["filing_date"]), MODEL_VERSION)
    update_case_forecast(case_data["id"], forecast_json=forecast.to_json(), model_version=forecast.model_version)
    return forecast


def case_cohort(court, case_type):
    try:
        row = historical_evidence().loc[(int(court[2]), float(case_type))]
        return {"resolved": int(row.resolved), "delayed": int(row.delayed),
                "median": round(float(row.median_months), 1)} if row.resolved else None
    except (KeyError, ValueError, TypeError, IndexError):
        return None


def _render_forecast(forecast: ForecastResult, generated_at: str | None, key, cohort, inputs):
    """Render a forecast result with styled visuals."""
    if not forecast.available:
        st.markdown(
            '<div class="empty-state">'
            '<div class="empty-icon"></div>'
            f'<div class="empty-text">Forecast unavailable</div>'
            f'<div class="empty-hint">{escape(forecast.unavailable_reason or "No estimate is available.")}</div>'
            '</div>',
            unsafe_allow_html=True,
        )
        if cohort:
            st.write(f"Historical comparison: {cohort['resolved']:,} resolved cases of this type at this court had a median duration of {cohort['median']} months.")
        return

    render_prediction_panel(forecast, cohort, key)
    duration, comparison = st.columns([1, 2], vertical_alignment="center")
    if forecast.median_months is not None:
        duration.metric("Estimated time to close", f"{forecast.median_months} months")
        duration.caption("From the filing date")
    comparison.write(f"Estimated chance of taking more than two years: **{forecast.delay_probability:.1%}**.")
    if cohort:
        comparison.write(f"Of {cohort['resolved']:,} similar closed cases at this court, "
                         f"{cohort['delayed']:,} took more than two years.")
    else:
        comparison.caption("No comparable closed cases are available for this court and case type.")
    with st.expander("Forecast charts"):
        workspace(view="forecast", key=f"forecast_panel_{key}", result=json.loads(forecast.to_json()), cohort=cohort, default=None)
    if forecast.median_months is None:
        st.info("The duration interval is unavailable. The delay-risk score is shown above.")
    with st.expander("What influenced the delay estimate?"):
        st.write("The model uses past case patterns to estimate the chance that this filing takes more than two years.")
        if st.checkbox("Show the three main factors", key=f"explain_{key}"):
            factors = explain_delay(*inputs, forecast.delay_probability)
            labels = {
                "Court mean duration": "Average time cases took at this court",
                "Court median duration": "Middle case duration at this court",
                "Historical duration feature for this case type": "Middle duration for this case type",
                "Average historical duration for this case type": "Average duration for this case type",
                "Estimated variation in case-type duration": "How much durations varied for this case type",
                "Court pending caseload": "Number of pending cases at this court",
                "Court clearance ratio": "Cases resolved compared with cases filed",
                "Court filing volume": "Number of filings per month at this court",
                "Court total cases": "Total cases recorded at this court",
                "Case-type code": "Type of case",
                "Court identifier": "Court handling the filing",
                "District identifier": "District handling the filing",
                "State code": "State handling the filing",
                "Filing day of week": "Day of the week the case was filed",
                "Month sin": "Time of year the case was filed",
                "Month cos": "Time of year the case was filed",
                "Dow sin": "Day of the week the case was filed",
                "Dow cos": "Day of the week the case was filed",
                "Is peak season": "Whether the case was filed in a busy season",
            }
            if factors:
                for factor in factors:
                    label = labels.get(factor["Factor"], factor["Factor"])
                    effect = "Higher estimated chance of delay" if factor["Influence"] == "Raised risk" else "Lower estimated chance of delay"
                    st.markdown(f"- **{label}** — {effect}")
                st.caption("These factors help explain the model's estimate. Several can push the estimate in opposite directions.")
            else:
                st.info("A breakdown is unavailable for this saved estimate.")
    st.caption("Use this estimate for planning. The actual case duration may differ.")
    with st.expander("Model details and limitations"):
        st.write("The model uses records from 2010–2018. Some historical summaries include outcomes that "
                 "would only have been known after a case was filed. This can make the model appear more "
                 "accurate in testing than it would be for new filings.")
        if generated_at:
            st.caption(f"Generated {generated_at[:19]} · Model {forecast.model_version}")



# ============================================================
# SIDEBAR
# ============================================================
st.sidebar.markdown('<div style="color:white;font-size:24px;font-weight:700">Justice-RX</div>'
                    '<div style="color:#b6d5ce;margin-bottom:18px">Court administration</div>',
                    unsafe_allow_html=True)


@st.cache_data
def historical_evidence():
    path = PROJECT_ROOT / "data" / "pune_historical_evidence.csv"
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path).set_index(["court_no", "type_name"])


def filing_steps(active):
    labels = ("Upload PDF", "Review fields", "View registered case")
    steps = []
    for i, label in enumerate(labels, 1):
        marker = str(i)
        attributes = ""
        if i == active:
            attributes = ' aria-current="step"'
        elif i < active:
            attributes = ' class="step-done"'
            marker = "✓"
        steps.append(f'<li{attributes}><b aria-hidden="true">{marker}</b>{label}</li>')
    return f'<ol class="filing-steps" aria-label="Filing progress">{"".join(steps)}</ol>'



def ongoing_cases(court):
    return [case for case in list_cases(*court) if case["stage"] not in ("disposed", "transferred")]


def show_filing(case_data, court, case_types):
    cid = case_data["id"]
    case_type = case_types.get(case_data["case_type"], case_data["case_type"])
    st.markdown(f'<h2 class="record-title">{escape(case_data["filing_reference"])}</h2>'
                f'<div class="record-type">{escape(str(case_type))}</div>', unsafe_allow_html=True)
    status = {"disposed": "Closed", "transferred": "Transferred"}.get(case_data["stage"], "Ongoing")
    st.caption(f"Filed {case_data['filing_date']} · {status}")
    for label, field in (("CNR", "cnr"), ("Local intake reference", "intake_reference")):
        if case_data.get(field):
            st.caption(f"{label}: {case_data[field]}")
    st.subheader("Duration forecast and historical evidence")
    forecast = case_forecast(case_data, court)
    if forecast is None:
        st.info("No original forecast was recorded for this filing.")
    else:
        inputs = (*court, case_data["case_type"], date.fromisoformat(case_data["filing_date"]))
        _render_forecast(forecast, forecast.generated_at, cid, case_cohort(court, case_data["case_type"]), inputs)
    render_case_extensions(case_data, court, forecast, case_cohort(court, case_data["case_type"]))
    if case_data["stage"] not in ("disposed", "transferred"):
        with st.expander("Close case"):
            st.caption("Closing moves this case to Solved Cases and makes its resources available for other cases.")
            if st.button("Close case", key=f"dispose_{cid}"):
                close_case(cid)
                return_to_filings("_".join(map(str, court)), "Solved Cases")
                st.rerun()


pages = ["Overview", "Cases", "Resources", "Scheduler"]
if "workspace_destination" in st.session_state:
    st.session_state["main_nav"] = st.session_state.pop("workspace_destination")
if st.session_state.get("main_nav") not in pages:
    st.session_state["main_nav"] = "Overview"
page = st.sidebar.radio("Workspace", pages, key="main_nav")

def open_filing(court_key, case_id):
    st.session_state[f"registered_case_{court_key}"] = case_id
    st.session_state.pop(f"review_registered_{court_key}", None)


def return_to_filings(court_key, section):
    st.session_state.pop(f"registered_case_{court_key}", None)
    st.session_state.pop(f"review_registered_{court_key}", None)
    st.session_state.pop(f"extracted_pdf_{court_key}", None)
    st.session_state[f"filings_section_{court_key}"] = section


def update_resource_quantity(court, kind, field, previous):
    target = st.session_state[field]
    if target == previous:
        return
    try:
        set_resource_counts(*court, {kind: target}, expected_counts={kind: previous}, protect_bookings=False)
    except ValueError as error:
        st.session_state[f"quantity_error_{court}"] = str(error)
    else:
        st.session_state[f"quantity_updated_{court}"] = True


def render_court_allocation(court, cases, resources):
    st.subheader("Resources by ongoing case")
    if not cases:
        st.info("Register a case at this court to see its assigned resources.")
        return
    st.caption("Each named resource is assigned once. Longer estimated cases get priority for extra resources.")
    by_id = {case["id"]: case for case in cases}
    durations = {}
    for cid, case in by_id.items():
        forecast = case_forecast(case, court)
        months = forecast.median_months if forecast and forecast.available else None
        durations[cid] = months if months is not None and isfinite(months) and months >= 0 else None

    allocations = allocate_resources(durations, resources)
    shortest = min((months for months in durations.values() if months is not None), default=None)
    for cid, assigned in allocations.items():
        months = durations[cid]
        with st.container(border=True):
            st.subheader(by_id[cid]["filing_reference"])
            if months is not None:
                st.caption(f"Estimated duration · {months:g} months")
            if assigned:
                st.markdown("**Assigned resources**")
                for resource in assigned:
                    st.text(resource["resource_name"])
            else:
                st.info("No resources assigned at the current quantities.")
            if assigned and months is not None and shortest is not None and months > shortest:
                st.caption("The forecast indicates this case will take longer, so it gets priority for extra resources.")
            elif months is None:
                st.caption("No duration estimate is available. This case stays eligible for a resource.")


def reset_workspace():
    reset_demo_courts()
    for key in list(st.session_state):
        if key != "authenticated":
            del st.session_state[key]
    st.session_state["reset_notice"] = True


with st.sidebar.expander("Reset demo workspace"):
    st.write("Erase all active and solved filings, saved forecasts and resource edits at both Pune courts. Each court starts with one clerk, one courtroom and one hearing session.")
    confirmed = st.checkbox("I want to erase both courts’ demo data", key="reset_confirmed")
    st.button("Reset both demo courts", disabled=not confirmed, on_click=reset_workspace)

if st.session_state.pop("reset_notice", False):
    st.success("Demo reset. Both Pune courts are ready for new filings.")

def render_banner(title):
    header_image = PROJECT_ROOT / "frontend" / "court-header.jpg"
    banner = ""
    if header_image.is_file():
        photo = base64.b64encode(header_image.read_bytes()).decode("ascii")
        banner = f"background-image:linear-gradient(95deg,#172f3cf2,#172f3c66),url(data:image/jpeg;base64,{photo})"
    st.markdown(f'<header class="court-banner" style="{banner}"><div><div class="eyebrow">JUSTICE-RX / COURT INTELLIGENCE</div><h1>{title}</h1></div></header>', unsafe_allow_html=True)


if page == "Overview":
    render_banner("Court overview")
    court_column, _, register_column = st.columns([3, 2, 1], vertical_alignment="center")
    with court_column:
        sc, dc, cn = court_selector("ov")
    with register_column:
        if st.button("Register filing", type="primary"):
            st.session_state["workspace_destination"] = "Cases"
            st.session_state["case_register_court"] = st.session_state["ov_court"]
            return_to_filings(f"{sc}_{dc}_{cn}", "Upload PDF")
            st.rerun()
    court = (sc, dc, int(cn))
    cases = ongoing_cases(court)
    loading = st.empty()
    loading.markdown('<div class="jrx-skeleton" aria-label="Loading court analytics"><span></span><span></span><span></span></div>', unsafe_allow_html=True)
    try:
        render_overview(court)
    finally:
        loading.empty()
    st.subheader(f"Ongoing cases ({len(cases)})")
    if cases:
        by_id = {case["id"]: case["filing_reference"] for case in cases}
        types = {**load_type_lookup(), **court_case_type_labels(*court)}
        st.dataframe([
            {"Filing": case["filing_reference"], "Case type": types.get(case["case_type"], case["case_type"]),
             "Filed": case["filing_date"]}
            for case in cases
        ], hide_index=True)
        selected = st.selectbox("Case to open", list(by_id), format_func=by_id.get, key=f"overview_case_{cn}")
        if st.button("Open case record"):
            st.session_state["workspace_destination"] = "Cases"
            st.session_state["case_register_court"] = st.session_state["ov_court"]
            open_filing(f"{sc}_{dc}_{cn}", selected)
            st.rerun()
    else:
        st.info("There are no ongoing cases at this court.")

elif page == "Cases":
    render_banner("Cases")
    st.markdown('<div class="page-desc">Register, upload, and review case filings</div>', unsafe_allow_html=True)
    st.markdown('<div class="divider"></div>', unsafe_allow_html=True)
    state_code, dist_code, court_no = court_selector(
        key_prefix="case_register"
    )

    if court_no is None:
        st.info("Select a court to register a filing or view its cases.")
    else:
        court = (state_code, dist_code, court_no)
        court_key = f"{state_code}_{dist_code}_{court_no}"
        local_types = court_case_type_labels(*court)
        case_types = {**load_type_lookup(), **local_types}

        # ── Tab layout: Upload PDF | Manual Entry | Case List ──
        detail_key = f"case_detail_{court_key}"
        focus_key = f"registered_case_{court_key}"
        focused = get_case(st.session_state[focus_key]) if focus_key in st.session_state else None
        if focused:
            with st.container(horizontal=True):
                if st.button("Upload another PDF", type="primary"):
                    return_to_filings(court_key, "Upload PDF")
                    st.rerun()
                if st.button("Back to case list"):
                    return_to_filings(court_key, "Solved Cases" if focused["stage"] == "disposed" else "Ongoing Cases")
                    st.rerun()
                if st.button("Review filing details"):
                    st.session_state[f"review_registered_{court_key}"] = focused["id"]
                if st.session_state.get(f"review_registered_{court_key}") == focused["id"]:
                    if st.button("View registered case"):
                        del st.session_state[f"review_registered_{court_key}"]
                        st.rerun()
            if st.session_state.get(f"review_registered_{court_key}") == focused["id"]:
                st.subheader("Registered filing details")
                st.table([{"Field": label, "Registered value": str(value or "Not recorded")}
                          for label, value in (("Filing reference", focused["filing_reference"]),
                                               ("Filing date", focused["filing_date"]),
                                               ("Case type", case_types.get(focused["case_type"], focused["case_type"])),
                                               ("CNR", focused.get("cnr")), ("Court", st.session_state["prototype_court"]))])
            else:
                if focused.get("document_pdf"):
                    detail, viewer = st.columns([3,2])
                    with viewer:
                        render_document(focused["document_pdf"], focused["id"])
                    with detail:
                        show_filing(focused, court, case_types)
                else:
                    show_filing(focused, court, case_types)
            st.stop()
        with st.expander("Case management workspace · search and preview", expanded=True):
            selected_record = render_case_workspace(court, case_types)
            if selected_record is not None:
                open_filing(court_key, selected_record)
                st.rerun()
        tab_upload, tab_list, tab_solved = st.tabs(["Upload PDF", "Ongoing Cases", "Solved Cases"], key=f"filings_section_{court_key}", on_change="rerun")

        # ────── TAB: PDF Upload ──────
        with tab_upload:
            progress = st.empty()
            progress.markdown(filing_steps(1), unsafe_allow_html=True)
            with st.container(key="filing_intake"):
                upload_column, options_column = st.columns([2, 1], gap="large")
                with upload_column:
                    st.markdown(
                        '<div class="intake-heading"><span class="intake-pdf" aria-hidden="true">PDF</span>'
                        '<div><h2>Upload a case filing</h2>'
                        '<p>Upload your PDF, then check the details we find.</p></div></div>',
                        unsafe_allow_html=True,
                    )
                    uploaded_file = st.file_uploader(
                        "Choose a PDF file", type=["pdf"],
                        key=f"pdf_upload_{court_key}",
                        label_visibility="collapsed",
                    )
                with options_column:
                    st.markdown(
                        '<div class="intake-options"><h3>Other ways to start</h3></div>',
                        unsafe_allow_html=True,
                    )
                    if int(court_no) == 2:
                        with st.expander("Try a sample filing"):
                            today = date.today()
                            used = {f["filing_reference"].upper() for f in list_cases(*court)}
                            serial = 1
                            while f"DEMO/{serial}/{today.year}" in used:
                                serial += 1
                            ref = f"DEMO/{serial}/{today.year}"
                            st.download_button(
                                "Download sample PDF",
                                data=create_sample_filing(ref, today),
                                file_name=f"Pune-Civil-{serial}-{today.year}.pdf",
                                mime="application/pdf",
                            )
                            st.caption("Upload the downloaded PDF to try the review step.")

            if uploaded_file is not None:
                file_bytes = uploaded_file.getvalue()
                valid, msg = validate_pdf(file_bytes)

                if not valid:
                    st.error(f"{msg}")
                else:
                    st.success(f"Valid PDF: {msg}")

                    progress.markdown(filing_steps(2), unsafe_allow_html=True)

                    # Extract pages
                    document_key = sha256(file_bytes).hexdigest()
                    extraction = st.session_state.get(f"extracted_pdf_{court_key}")
                    if extraction is None or extraction[0] != document_key:
                        loading = st.empty()
                        loading.markdown('<div class="jrx-skeleton" aria-label="Extracting document"><span></span><span></span><span></span></div>', unsafe_allow_html=True)
                        try:
                            with st.spinner("Extracting text from PDF..."):
                                extraction = (document_key, extract_pages(file_bytes, use_ocr=True))
                        finally:
                            loading.empty()
                            st.session_state[f"extracted_pdf_{court_key}"] = extraction
                    pages = extraction[1]

                    # Show page summary
                    text_pages = sum(1 for p in pages if p.has_text)
                    ocr_pages = sum(1 for p in pages if p.needs_ocr)
                    st.markdown(f"**Pages:** {len(pages)} total | {text_pages} with text | {ocr_pages} needing OCR")

                    if ocr_pages > 0:
                        ocr_ok, ocr_msg = ocr_available()
                        if ocr_ok:
                            st.warning("OCR could not read every page. Review the extracted text and enter missing fields manually.")
                        else:
                            st.warning(f"{ocr_pages} page(s) need OCR but: {ocr_msg}. "
                                       "You can still review and manually complete the extracted fields.")

                    # Show page details in expander
                    with st.expander("Page-by-page extraction", expanded=False):
                        for p in pages:
                            status = "Text" if p.has_text else "Needs OCR"
                            st.markdown(f"**Page {p.page_number}** — {status} ({p.char_count} chars)")
                            if p.has_text and p.text:
                                st.text(p.text[:500] + ("..." if len(p.text) > 500 else ""))

                    # Extract fields
                    fields = extract_fields(pages)
                    if not text_pages:
                        st.warning(
                            f"{uploaded_file.name}: no page had enough extractable text. "
                            "If this is a scan, enter the filing details manually or upload "
                            "a PDF with selectable text."
                        )
                    elif not any((fields.cnr, fields.filing_reference, fields.filing_date,
                                  fields.case_type, fields.court_name)):
                        st.warning(
                            f"{uploaded_file.name}: text was extracted, but no filing fields "
                            "were recognized. Open Page-by-page extraction to check the text, "
                            "then enter the details manually."
                        )

                    st.markdown('<div class="divider"></div>', unsafe_allow_html=True)
                    st.markdown('<div class="section-header">Extracted Fields — Review & Correct</div>', unsafe_allow_html=True)
                    st.caption("Fields are auto-extracted from the document. Please review and correct before saving.")

                    if not case_types:
                        st.warning("Case type directory unavailable. Registration requires it.")
                    else:
                        review_key = f"pdf_review_{court_key}_{document_key}"
                        detected_type = fields.case_type.casefold() if fields.case_type else ""
                        matches = [
                            code for code, name in local_types.items()
                            if detected_type and name.strip().casefold() == detected_type
                        ]
                        if fields.case_type_code in matches:
                            matches = [fields.case_type_code]
                        sorted_types = sorted(case_types, key=lambda code: (
                            code not in local_types, case_types[code].casefold(), code
                        ))
                        default_idx = sorted_types.index(matches[0]) if len(matches) == 1 else None
                        missing = []
                        suggested_date = fields.filing_date
                        if suggested_date and suggested_date > date.today():
                            st.warning("The PDF shows a future filing date. Enter the correct date below.")
                            suggested_date = None
                        if not suggested_date:
                            missing.append("enter the filing date")
                        if default_idx is None:
                            missing.append("select the case type")
                        if missing:
                            st.info("To register this case, " + " and ".join(missing) + ".")
                        else:
                            st.info("We found the filing date and case type. Check the details below before reviewing the forecast.")
                        with st.container(border=True):
                            cnr_val = st.text_input(
                                "CNR (Case Number Record)",
                                key=f"{review_key}_cnr",
                                value=fields.cnr or "",
                                help="Official CNR if present. Leave blank if not available.",
                            )
                            if fields.cnr_source:
                                st.caption("From the PDF")
                                st.text(fields.cnr_source)
                            ref_val = st.text_input(
                                "Filing Reference *",
                                key=f"{review_key}_reference",
                                value=fields.filing_reference or "",
                                help="Case number, filing number, or petition number. "
                                     "If blank, a local intake reference will be generated.",
                            )
                            if fields.filing_ref_source:
                                st.caption("From the PDF")
                                st.text(fields.filing_ref_source)
                            filing_date_val = st.date_input(
                                "Filing Date *",
                                key=f"{review_key}_date",
                                value=suggested_date,
                                max_value=date.today(),
                                help="When was the case filed? Must be explicitly set.",
                            )
                            if fields.filing_date_source:
                                st.caption("From the PDF")
                                st.text(fields.filing_date_source)
                            if detected_type and default_idx is None:
                                st.caption(f"Detected category: {detected_type}. Select the exact filing type.")

                            type_code = st.selectbox(
                                "Case Type *",
                                key=f"{review_key}_type",
                                options=sorted_types,
                                index=default_idx,
                                placeholder="Select case type",
                                format_func=lambda code: f"{case_types[code]} ({code})",
                            )

                            if fields.case_type_source:
                                st.caption("From the PDF")
                                st.text(fields.case_type_source)
                            # Court mismatch warning
                            if fields.court_name:
                                st.info(f"Court mentioned in document: **{fields.court_name}**. "
                                        "Verify this matches the selected court above.")

                            if fields.raw_dates:
                                with st.expander("Other dates in the PDF"):
                                    for found_date, context in fields.raw_dates[:8]:
                                        st.text(f"{found_date} | {context}")

                        draft_forecast = None
                        if filing_date_val is not None and type_code is not None:
                            inputs = (*court, type_code, filing_date_val)
                            draft_forecast = filing_forecast(court, type_code, filing_date_val, MODEL_VERSION)
                            st.subheader("Review the delay prediction")
                            _render_forecast(draft_forecast, draft_forecast.generated_at, review_key,
                                             case_cohort(court, type_code), inputs)
                        retain_pdf = st.checkbox("Retain original PDF with this case (demo database; not encrypted at rest)", key=f"{review_key}_retain", value=False)
                        confirm_btn = st.button("Confirm & Register Case", type="primary",
                                                key=f"{review_key}_confirm", disabled=draft_forecast is None)

                        if confirm_btn:
                            if filing_date_val is None:
                                st.error("Filing date is required. The document did not contain a "
                                         "recognizable filing date — please enter it manually.")
                            elif type_code is None:
                                st.error("Select a case type.")
                            else:
                                try:
                                    case_id = register_case(
                                        *court,
                                        filing_reference=ref_val if ref_val.strip() else "",
                                        filing_date=filing_date_val,
                                        case_type=type_code,
                                        cnr=cnr_val.strip() if cnr_val.strip() else None,
                                        source="pdf_upload",
                                        document_pdf=file_bytes if retain_pdf else None,
                                        forecast_json=draft_forecast.to_json(),
                                        model_version=draft_forecast.model_version,
                                    )
                                    st.success(f"Case registered (ID: {case_id})")
                                    open_filing(court_key, case_id)
                                    st.rerun()
                                except ValueError as error:
                                    st.error(str(error))

        # ────── TAB: Manual Entry ──────
        with options_column, st.expander("Enter details manually"):
            st.markdown('<div class="section-header">Register a Filing Manually</div>', unsafe_allow_html=True)
            if case_types:
                with st.form(f"register_filing_{court_key}"):
                    reference = st.text_input(
                        "Filing reference",
                        key=f"reference_{court_key}",
                    )
                    filing_date = st.date_input(
                        "Filing date",
                        value=date.today(),
                        max_value=date.today(),
                        key=f"filing_date_{court_key}",
                    )
                    type_code = st.selectbox(
                        "Case type",
                        options=sorted(case_types, key=case_types.get),
                        index=None,
                        placeholder="Search for a case type",
                        format_func=lambda code: f"{case_types[code]} ({code})",
                        key=f"case_type_{court_key}",
                    )
                    submitted = st.form_submit_button("Register filing")

                if submitted:
                    if type_code is None:
                        st.error("Select a case type.")
                    else:
                        try:
                            case_id = register_case(
                                *court,
                                filing_reference=reference,
                                filing_date=filing_date,
                                case_type=type_code,
                            )
                        except ValueError as error:
                            st.error(str(error))
                        else:
                            st.success(f"Registered filing {reference.strip() or '(auto-ref)'} (ID: {case_id})")
                            open_filing(court_key, case_id)
                            st.rerun()
            else:
                st.warning("The case type directory is unavailable. Registration requires it.")

        # ────── TAB: Case List ──────
        selected_case_id = None
        with tab_list:
            st.markdown('<div class="section-header">Ongoing cases at this court</div>', unsafe_allow_html=True)
            filings = ongoing_cases(court)
            type_lookup_map = case_types or {}

            if filings:
                # Styled case rows
                for f in filings:
                    type_name = type_lookup_map.get(f["case_type"], f["case_type"])
                    forecast = case_forecast(f, court)
                    has_forecast = "Available" if forecast and forecast.available else "Unavailable"
                    source_badge = "PDF upload" if f.get("source") == "pdf_upload" else "Manual entry"
                    st.markdown(
                        f'<div class="case-row">'
                        f'<strong>{escape(f["filing_reference"])}</strong> &nbsp;'
                        f'<span class="stage-badge stage-registered">ONGOING</span> &nbsp;'
                        f'<span class="resource-type-badge ">{source_badge}</span> &nbsp;'
                        f'<span style="color:#64748b;font-size:0.85rem;">'
                        f'{f["filing_date"]} · {escape(str(type_name))} · Forecast: {has_forecast}</span>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )

                # Case detail viewer
                st.markdown('<div class="divider"></div>', unsafe_allow_html=True)
                case_ids = [f["id"] for f in filings]
                selected_case_id = st.selectbox(
                    "View case detail:",
                    options=case_ids, index=None,
                    key=detail_key,
                    format_func=lambda cid: next(
                        (f"{f['filing_reference']} ({f['filing_date']})" for f in filings if f["id"] == cid),
                        str(cid)
                    ),
                )
            else:
                st.markdown(
                    '<div class="empty-state">'
                    '<div class="empty-icon"></div>'
                    '<div class="empty-text">No filings registered at this court yet</div>'
                    '<div class="empty-hint">Upload a PDF or enter a case manually in the tabs above</div>'
                    '</div>',
                    unsafe_allow_html=True,
                )

            if selected_case_id is not None:
                if st.button("Open case record"):
                    open_filing(court_key, selected_case_id)
                    st.rerun()
        with tab_solved:
            solved = [c for c in list_cases(*court) if c["stage"] == "disposed"]
            if solved:
                rows = []
                for c in solved:
                    completed = (c["completed_at"] or "")[:10]
                    elapsed = (date.fromisoformat(completed) - date.fromisoformat(c["filing_date"])).days if completed else None
                    rows.append({"Filing": c["filing_reference"], "Case type": case_types.get(c["case_type"], c["case_type"]),
                                 "Filed": c["filing_date"], "Completed": completed or "Unknown", "Actual days": elapsed})
                st.table(rows)
                by_id = {c["id"]: c["filing_reference"] for c in solved}
                solved_id = st.selectbox("Open solved case", list(by_id), index=None, format_func=by_id.get)
                if solved_id is not None:
                    if st.button("Open solved record"):
                        open_filing(court_key, solved_id)
                        st.rerun()
            else:
                st.info("Completed cases at this court will appear here.")


# ============================================================
# PAGE: RESOURCES
# ============================================================
elif page == "Scheduler":
    render_banner("Intelligent hearing scheduler")
    sc, dc, cn = court_selector("scheduler")
    render_scheduler((sc, dc, int(cn)))

elif page == "Resources":
    render_banner("Court Resources")
    st.markdown('<div class="page-desc">Set resource quantities and see the allocation for each case</div>', unsafe_allow_html=True)
    st.markdown('<div class="divider"></div>', unsafe_allow_html=True)

    sc, dc, cn = court_selector(key_prefix="res")

    if sc and dc and cn and cn != "__ALL__":
        court_args = (sc, dc, int(cn))

        resources = list_resources(*court_args)
        saved = {kind: sum(r["resource_type"] == kind for r in resources) for kind in RESOURCE_LABELS}

        st.subheader("Available quantities")
        st.caption("Change a quantity to save it and refresh allocations for every pending case.")
        if error := st.session_state.pop(f"quantity_error_{court_args}", None):
            st.error(error)
        if st.session_state.pop(f"quantity_updated_{court_args}", False):
            st.success("Resource quantities saved and allocations updated.")
        for column, (kind, label) in zip(st.columns(3), RESOURCE_LABELS.items()):
            field = f"live_quantity_{court_args}_{kind}"
            st.session_state[field] = saved[kind]
            column.number_input(f"{label}s", min_value=0, step=1, key=field,
                                on_change=update_resource_quantity,
                                args=(court_args, kind, field, saved[kind]))

        render_court_allocation(court_args, ongoing_cases(court_args), resources)

    else:
        st.info("Select a specific court to manage resources.")


# ============================================================
# FOOTER
st.sidebar.caption("Maharashtra · Pune district")
