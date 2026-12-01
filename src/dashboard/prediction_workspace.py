"""Prediction UX: present saved estimates without altering model outputs."""
import json
from math import isfinite
import streamlit as st
import plotly.graph_objects as go
from src.prediction import explain_delay
from src.dashboard.command_center import plot, COLORS
from src.dashboard.operational_extensions import confidence


def valid_number(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and isfinite(value)


def duration_intervals(forecast):
    lo,mid,hi = forecast.lower_months,forecast.median_months,forecast.upper_months
    outer = (lo,mid,hi) if all(valid_number(v) for v in (lo,mid,hi)) and 0<=lo<=mid<=hi else None
    q1,q3 = forecast.q25_months,forecast.q75_months
    inner = (q1,q3) if outer and all(valid_number(v) for v in (q1,q3)) and lo<=q1<=mid<=q3<=hi else None
    return outer,inner


def render_prediction_workspace(forecast, generated_at, key, cohort, inputs):
    st.caption("PREDICTION INTELLIGENCE / HISTORICAL PROTOTYPE")
    if not forecast.available:
        st.warning(forecast.unavailable_reason or "No model estimate is available for this filing.")
        if cohort:
            st.write(f"Historical same-court/type median: {cohort['median']} months across {cohort['resolved']:,} resolved cases.")
        return
    p = forecast.delay_probability
    p = p if valid_number(p) and 0<=p<=1 else None
    outer,inner = duration_intervals(forecast)
    score = confidence(forecast,cohort)
    median = forecast.median_months
    risk = "Unavailable" if p is None else "High" if p>=.5 else "Moderate" if p>=.25 else "Low"
    cols = st.columns(4)
    cols[0].metric("Delay probability",f"{p:.1%}" if p is not None else "—")
    cols[1].metric("Estimated median",f"{median:g} mo" if valid_number(median) else "—")
    cols[2].metric("Duration interval",f"{outer[0]:g}–{outer[2]:g} mo" if outer else "—")
    cols[3].metric("Evidence quality",f"{score}/100" if score is not None else "—",help="Heuristic, not calibrated confidence.")
    st.caption("Delay means duration greater than 24 months from filing. Risk bands are display thresholds, not judicial priority.")
    overview, evidence, drivers, audit = st.tabs(["Forecast & uncertainty","Historical evidence","Model drivers","Model notes"])
    with overview:
        a,b=st.columns([2,1])
        with a:
            with st.container(border=True):
                st.subheader("Duration uncertainty")
                if outer:
                    lo,mid,hi=outer
                    fig=go.Figure()
                    fig.add_scatter(x=[lo,hi],y=[0,0],mode="lines+markers",line=dict(color=COLORS[1],width=12),name="Reported outer interval")
                    if inner:
                        fig.add_scatter(x=list(inner),y=[0,0],mode="lines",line=dict(color=COLORS[0],width=22),name="25th–75th percentile")
                    fig.add_scatter(x=[mid],y=[0],mode="markers",marker=dict(size=16,color="#ffffff",line=dict(color=COLORS[0],width=2)),name="Median")
                    fig.add_vline(x=24,line_dash="dot",line_color=COLORS[2],annotation_text="24-month threshold")
                    fig.update_yaxes(visible=False,range=[-1,1])
                    fig.update_xaxes(title="Months from filing",rangemode="tozero")
                    plot(fig,f"pred_interval_{key}",height=260)
                    st.caption("Reported 5th–95th percentile bounds; central interval shown only when ordered quantiles are available. Actual coverage is not guaranteed.")
                else:
                    st.info("A valid duration interval is unavailable.")
        with b:
            with st.container(border=True):
                st.subheader("Delay risk profile")
                if p is not None:
                    fig=go.Figure(go.Indicator(mode="gauge+number",value=p*100,number={"suffix":"%"},
                        gauge={"axis":{"range":[0,100]},"bar":{"color":COLORS[0] if p<.25 else COLORS[2] if p<.5 else COLORS[3]},
                        "steps":[{"range":[0,25],"color":"#234744"},{"range":[25,50],"color":"#504638"},{"range":[50,100],"color":"#503943"}]}))
                    plot(fig,f"pred_risk_{key}",height=260)
                    st.caption(f"{risk} estimated risk · review with historical evidence.")
                else:
                    st.info("Risk estimate unavailable.")
        if score is not None:
            st.progress(score/100,text=f"Evidence quality: {score}/100")
        st.caption("Evidence quality combines sample support and relative interval width. It is not the probability that the prediction is correct.")
    with evidence:
        st.subheader("Comparable historical cases")
        if cohort and cohort.get("resolved",0)>0:
            n=int(cohort["resolved"]); delayed=int(cohort["delayed"])
            if 0<=delayed<=n:
                historical=delayed/n
                a,b,c=st.columns(3)
                a.metric("Resolved cases",f"{n:,}")
                b.metric("Historical median",f"{cohort['median']:g} mo")
                c.metric("Historical delay rate",f"{historical:.1%}")
                labels=["Historical cohort"]+(["Current model estimate"] if p is not None else [])
                values=[historical*100]+([p*100] if p is not None else [])
                fig=go.Figure(go.Bar(x=values,y=labels,orientation="h",marker_color=COLORS[:len(values)],text=[f"{v:.1f}%" for v in values],textposition="auto"))
                fig.update_xaxes(range=[0,100],title="Delay rate / estimated probability (%)")
                plot(fig,f"pred_comparison_{key}",height=250)
                st.caption("Same court and case type aggregate. Historical frequency is not an individualized prediction.")
            else:
                st.info("Historical counts are inconsistent; comparison hidden.")
        else:
            st.info("No matching historical cohort.")
    with drivers:
        st.subheader("Factors behind this estimate")
        st.caption("Signed TreeSHAP contributions in log-odds, not percentage-point changes or causal effects.")
        if p is not None and st.checkbox("Calculate explanation",key=f"pred_shap_{key}"):
            try:
                with st.spinner("Calculating model explanation..."):
                    factors=explain_delay(*inputs,p)
            except (ValueError,TypeError,AttributeError,OSError):
                factors=[]
            if factors:
                labels=[f["Factor"] for f in factors]
                vals=[f["Log-odds contribution"] for f in factors]
                fig=go.Figure(go.Bar(x=vals,y=labels,orientation="h",marker_color=[COLORS[3] if v>0 else COLORS[0] for v in vals]))
                fig.update_yaxes(autorange="reversed")
                fig.update_xaxes(title="Signed log-odds contribution",zeroline=True)
                plot(fig,f"pred_shap_chart_{key}",height=300)
                st.dataframe(factors,hide_index=True)
                st.caption("Top available contributions only; they do not sum to the full prediction without the baseline and remaining features.")
            else:
                st.info("No explanation matched this saved score or the model assets are unavailable.")
    with audit:
        st.warning("Training data covers 2010–2018. Historical aggregates may contain information unavailable at filing time, so reported performance may be optimistic.")
        st.write("Model version:",forecast.model_version)
        st.write("Generated:",generated_at or forecast.generated_at or "Not recorded")
        st.write("Use for administrative planning only; not a judicial decision or guaranteed disposal date.")
        payload={"forecast":json.loads(forecast.to_json()),"historical_cohort":cohort,"evidence_quality_heuristic":score}
        st.download_button("Export forecast evidence (JSON)",json.dumps(payload,indent=2,default=str),file_name="forecast-evidence.json",mime="application/json",key=f"pred_export_{key}")
