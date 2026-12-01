"""Operational analytics and scheduling for the Pune prototype."""
import json
from html import escape
import plotly.graph_objects as go
from datetime import date, timedelta, time
from math import isfinite
import pandas as pd
import streamlit as st
import plotly.express as px
from src.case_store import list_cases
from src.case_planner import plan_queue, approve_proposal, TASK_DEFINITIONS
from src.resource_store import list_bookings, case_booking_history, complete_case_booking, list_resources, reschedule_case_task


PALETTE = ["#57c4bb", "#7299e4", "#e5b76f", "#a3a9dc", "#8cb8a7"]


def styled(fig):
    fig.update_layout(template="plotly_dark", font=dict(family="Arial, sans-serif", color="#c9d9e8", size=12),
                      paper_bgcolor="#182639", plot_bgcolor="#182639", colorway=PALETTE,
                      margin=dict(l=28,r=22,t=64,b=36), height=320,
                      title_font=dict(size=17,color="#e3edf6"), legend_title_text="")
    fig.update_xaxes(gridcolor="#304155", zeroline=False, automargin=True)
    fig.update_yaxes(gridcolor="#304155", zeroline=False, automargin=True)
    return fig


def chart(fig, key):
    st.plotly_chart(styled(fig), key=key, config={"displaylogo":False,"scrollZoom":False,"responsive":True})


def confidence(forecast, cohort):
    """Heuristic evidence quality, not a calibrated probability of correctness."""
    if not forecast or not forecast.available or not cohort:
        return None
    values = (forecast.lower_months, forecast.upper_months, forecast.median_months)
    if any(v is None or not isfinite(v) for v in values):
        return None
    lo, hi, mid = values
    if not 0 <= lo <= mid <= hi:
        return None
    support = min(1, max(0, cohort['resolved']) / 100)
    precision = 1 / (1 + (hi-lo)/max(mid, 1))
    return round(100 * (0.5*support + 0.5*precision))


def render_case_extensions(case, court, forecast, cohort):
    st.subheader("Forecast evidence quality")
    score = confidence(forecast, cohort)
    if score is None:
        st.info("Confidence unavailable: historical support or duration interval is missing.")
    else:
        gauge, detail = st.columns([1,2], vertical_alignment="center")
        with gauge:
            fig = go.Figure(go.Indicator(mode="gauge+number", value=score, number={"suffix":"/100"},
                gauge={"axis":{"range":[0,100]}, "bar":{"color":"#236b65"},
                       "bgcolor":"#e8efec","borderwidth":0}))
            fig.update_layout(height=210,margin=dict(l=24,r=24,t=22,b=12),paper_bgcolor="#182639",font={"color":"#e3edf6"})
            st.plotly_chart(fig,key=f"confidence_{case['id']}",config={"displayModeBar":False})
        with detail:
            st.metric("Evidence quality (heuristic)", f"{score}/100")
            st.progress(score/100)
        st.caption("Equal weighting of historical sample support (capped at 100 cases) and relative interval precision. Not calibrated confidence; historical feature leakage remains.")
        st.write(f"Historical support: {cohort['resolved']:,} resolved cases. Estimated interval: {forecast.lower_months:g}–{forecast.upper_months:g} months.")
    st.subheader("Similar case finder")
    if cohort:
        st.metric("Historical same-court/type median", f"{cohort['median']} months")
        st.bar_chart(pd.DataFrame({"Outcome": ["Over two years", "Within two years"], "Cases": [cohort['delayed'], cohort['resolved']-cohort['delayed']]}).set_index("Outcome"))
    else:
        st.info("No matching historical aggregate is available.")
    candidates = []
    filed = date.fromisoformat(case["filing_date"])
    for other in list_cases(*court):
        if other["id"] == case["id"] or other["stage"] != "disposed" or not other.get("completed_at"):
            continue
        if other["case_type"] != case["case_type"]:
            continue
        other_date = date.fromisoformat(other["filing_date"])
        duration = (date.fromisoformat(other["completed_at"][:10])-other_date).days
        if duration < 0:
            continue
        candidates.append({"Filing":other["filing_reference"], "Filed":other["filing_date"], "Actual days":duration, "Filing date distance (days)":abs((filed-other_date).days)})
    candidates.sort(key=lambda r:r["Filing date distance (days)"])
    if candidates:
        df = pd.DataFrame(candidates[:10])
        st.dataframe(df, hide_index=True)
        st.plotly_chart(px.bar(df, x="Filing", y="Actual days", title="Closest locally completed cases"), key=f"similar_{case['id']}")
    else:
        st.caption("No locally completed matching records yet. Historical data contains aggregate evidence, not individual case records.")
    st.subheader("Case lifecycle")
    stages = ["registered","scrutiny_scheduled","scrutinized","hearing_scheduled","heard","disposed"]
    labels = ["Registered","Scrutiny booked","Scrutiny complete","Hearing booked","Hearing complete","Disposed"]
    current = stages.index(case["stage"]) if case["stage"] in stages else None
    if current is not None:
        for i, col in enumerate(st.columns(3)):
            with col:
                for j in (i, i+3):
                    marker = "✓" if j < current else "●" if j == current else "○"
                    st.write(f"{marker} {labels[j]}")
        st.caption("Workflow sequence; prior milestones are inferred from stage, not independently verified.")
    st.subheader("Recorded event history")
    events = [{"Event":"Filed", "Date":case["filing_date"], "Status":"Recorded"}]
    if case.get("created_at"):
        events.append({"Event":"Registered in system","Date":case["created_at"],"Status":"Recorded"})
    for b in case_booking_history(case["id"]):
        events.append({"Event":f"{b['task_type'] or 'Booking'} · {b['resource_name']}", "Date":f"{b['booking_date']}T{b['start_time']}", "Status":b["status"]})
    if case.get("ready_at"):
        events.append({"Event":"Last readiness update","Date":case["ready_at"],"Status":"Recorded"})
    if case.get("completed_at"):
        events.append({"Event":"Disposed","Date":case["completed_at"],"Status":"Recorded"})
    ordered = sorted(events,key=lambda e:e["Date"])
    items = []
    for event in ordered:
        label, when, status = (escape(str(event[k])) for k in ("Event","Date","Status"))
        items.append(f'<div style="position:relative;padding:0 0 18px 20px;border-left:2px solid #b8d0c9;margin-left:8px"><span style="position:absolute;left:-6px;top:5px;width:10px;height:10px;border-radius:50%;background:#236b65"></span><strong style="color:#e3edf6">{label}</strong><div style="font-size:.82rem;color:#a9bdce">{when.replace("T"," ")} · {status}</div></div>')
    st.markdown('<div style="background:#182639;border:1px solid #304155;border-radius:14px;padding:22px">'+''.join(items)+'</div>',unsafe_allow_html=True)
    st.caption("Current stage: "+case["stage"].replace("_"," ").title()+". Booking dates are reservations, not proof of completed hearings.")


def render_overview(court):
    cases = list_cases(*court)
    today = date.today()
    end = today + timedelta(days=6)
    bookings = list_bookings(*court,from_date=today.isoformat(),to_date=end.isoformat())
    active = [c for c in cases if c["stage"] not in ("disposed","transferred")]
    closed = [c for c in cases if c["stage"] == "disposed"]
    probs = []
    for c in active:
        try:
            f=json.loads(c.get("forecast_json") or "{}")
            p=f.get("delay_probability")
            if f.get("available") and p is not None and isfinite(p) and 0 <= p <= 1:
                probs.append(p)
        except (ValueError,TypeError):
            continue
    hearings = {(b["case_id"],b["booking_date"],b["start_time"]) for b in bookings if b["task_type"]=="hearing"}
    for col,(label,value) in zip(st.columns(4),[("Total filings",len(cases)),("Active cases",len(active)),("Disposed cases",len(closed)),("Hearings next 7 days",len(hearings))]):
        col.metric(label,value)
    ages=[(today-date.fromisoformat(c["filing_date"])).days for c in active]
    for col,(label,value) in zip(st.columns(4),[("Mean active age",f"{sum(ages)/len(ages):.0f} days" if ages else "—"),("High delay risk (≥50%)",sum(p>=.5 for p in probs) if probs else "—"),("Active forecasts available",f"{len(probs)}/{len(active)}"),("Configured resources",len(list_resources(*court)))]):
        col.metric(label,value)
    st.subheader("Case analytics")
    if cases:
        df=pd.DataFrame(cases)
        df["Month"]=pd.to_datetime(df["filing_date"]).dt.to_period("M").astype(str)
        a,b=st.columns([1,2])
        with a:
            stage = df.assign(Stage=df["stage"].str.replace("_"," ").str.title()).groupby("Stage").size().reset_index(name="Cases")
            chart(px.pie(stage,names="Stage",values="Cases",hole=.65,title="Case lifecycle",color_discrete_sequence=PALETTE),"ops_stage")
        with b:
            trend = df.groupby("Month").size().reset_index(name="Filings")
            fig = px.area(trend,x="Month",y="Filings",title="Registered filings by month",color_discrete_sequence=PALETTE)
            chart(fig,"ops_month")
        st.plotly_chart(px.bar(df.groupby("case_type").size().nlargest(10).reset_index(name="Cases"),x="case_type",y="Cases",title="Top case types (codes)"),key="ops_types")
    if probs:
        st.plotly_chart(px.histogram(x=probs,nbins=10,range_x=[0,1],labels={"x":"Delay probability"},title="Saved active forecasts"),key="ops_risk")
    if bookings:
        df=pd.DataFrame(bookings)
        st.plotly_chart(px.bar(df.groupby(["booking_date","resource_type"]).size().reset_index(name="Reservations"),x="booking_date",y="Reservations",color="resource_type",title="Resource reservations next 7 days"),key="ops_bookings")
    if not cases:
        st.info("Register a filing to populate court analytics. No example statistics are displayed.")
    st.subheader("Action center")
    attention = [c for c in active if c["stage"] in ("registered","scrutinized")]
    if attention:
        rows = [{"Filing":c["filing_reference"],"Next action":"Registry scrutiny" if c["stage"]=="registered" else "Schedule hearing","Filed":c["filing_date"]} for c in attention]
        st.dataframe(pd.DataFrame(rows),hide_index=True)
    else:
        st.caption("No active cases waiting for a scrutiny or hearing reservation.")
    st.caption("Operational statistics reflect local registered cases, not statewide historical totals.")


def render_scheduler(court):
    st.caption("Earliest feasible slots in ready-queue order, respecting resource rosters and existing bookings. Human approval required.")
    cases={c["id"]:c for c in list_cases(*court)}
    plans=plan_queue(*court)
    ready = sum(bool(p.proposed_date) and not p.bottleneck for p in plans.values())
    for col,(label,value) in zip(st.columns(3),[("Ready queue",len(plans)),("Slots proposed",ready),("Awaiting capacity",len(plans)-ready)]):
        col.metric(label,value)
    st.subheader("Review proposed slots")
    if not plans:
        st.info("No ready cases awaiting scheduling.")
    for cid,p in plans.items():
        with st.container(border=True):
            st.write(f"**{cases[cid]['filing_reference']} — {p.task_name}**")
            if p.bottleneck:
                st.warning(p.bottleneck)
            else:
                st.write(f"{p.proposed_date} · {p.proposed_start}–{p.proposed_end} · {p.resource_name}")
                if st.button("Approve slot",key=f"sched_approve_{cid}"):
                    ok,msg=approve_proposal(p)
                    if ok:
                        st.session_state["scheduler_message"]=msg
                        st.rerun()
                    st.error(msg)
    if msg:=st.session_state.pop("scheduler_message",None):
        st.success(msg)
    st.subheader("Confirmed schedule")
    left, middle, right = st.columns(3)
    with left:
        view = st.radio("Calendar view", ["Day", "Week", "Month"], horizontal=True)
    with middle:
        today = st.date_input("Starting date", value=date.today(), key="scheduler_date")
    with right:
        resource_filter = st.selectbox("Resource type", ["All", "courtroom", "staff", "session"])
    days = {"Day":1,"Week":7,"Month":30}[view]
    bookings=list_bookings(*court,from_date=today.isoformat(),to_date=(today+timedelta(days=days-1)).isoformat())
    if resource_filter != "All":
        bookings = [b for b in bookings if b["resource_type"] == resource_filter]
    if bookings:
        df=pd.DataFrame(bookings)
        df["Start"]=pd.to_datetime(df["booking_date"]+" "+df["start_time"])
        df["End"]=pd.to_datetime(df["booking_date"]+" "+df["end_time"])
        chart(px.timeline(df,x_start="Start",x_end="End",y="resource_name",color="task_type",hover_data=["case_id"],title=f"{view} resource calendar",color_discrete_sequence=PALETTE),"sched_calendar")
        st.dataframe(df[["case_id","resource_name","booking_date","start_time","end_time","task_type"]],hide_index=True)
    else:
        st.info("No confirmed upcoming reservations.")
    st.subheader("Move a reservation")
    tasks = {(b["case_id"],b["task_type"],b["booking_date"],b["start_time"]) for b in bookings
             if b["case_id"] in cases and cases[b["case_id"]]["stage"] == str(b["task_type"])+"_scheduled"}
    if tasks:
        task = st.selectbox("Reservation", sorted(tasks), format_func=lambda t: f"{cases[t[0]]['filing_reference']} · {t[1]} · {t[2]} {t[3]}")
        with st.form("move_reservation"):
            day = st.date_input("New date", value=date.fromisoformat(task[2]), min_value=date.today())
            clock = st.time_input("New start time", value=time.fromisoformat(task[3]), step=900)
            if st.form_submit_button("Validate and move", type="primary"):
                ok,msg = reschedule_case_task(*task,day.isoformat(),clock.strftime("%H:%M"))
                if ok:
                    st.session_state["scheduler_message"]=msg
                    st.rerun()
                st.error(msg)
    else:
        st.caption("No movable reservations in the selected calendar range.")
    st.subheader("Complete scheduled tasks")
    for cid,c in cases.items():
        for task,definition in TASK_DEFINITIONS.items():
            if c["stage"]==task+"_scheduled":
                if st.button(f"Complete {definition['name']} · {c['filing_reference']}",key=f"sched_complete_{cid}_{task}"):
                    if complete_case_booking(cid,task,definition["next_stage"]):
                        st.rerun()
                    st.warning("Task can only be completed after its confirmed booking ends.")


def render_prediction_panel(forecast, cohort, key):
    risk = forecast.delay_probability
    a,b,d = st.columns(3)
    a.metric("Delay risk", f"{risk:.1%}" if risk is not None else "Unavailable")
    b.metric("Median duration", f"{forecast.median_months:g} months" if forecast.median_months is not None else "Unavailable")
    score = confidence(forecast, cohort)
    d.metric("Evidence quality", f"{score}/100" if score is not None else "Unavailable")
    lo, mid, hi = forecast.lower_months, forecast.median_months, forecast.upper_months
    if all(v is not None and isfinite(v) for v in (lo,mid,hi)) and 0 <= lo <= mid <= hi:
        fig = go.Figure(go.Scatter(x=[mid], y=["Duration estimate"], mode="markers",
            marker=dict(size=14,color=PALETTE[0]), error_x=dict(type="data", symmetric=False,
            array=[hi-mid], arrayminus=[mid-lo], color=PALETTE[1], thickness=5, width=12)))
        fig.update_xaxes(title="Months from filing", rangemode="tozero")
        fig.update_layout(title=f"Estimated interval · {lo:g}–{hi:g} months")
        chart(fig, f"interval_{key}")
    st.caption("Historical prototype forecast. Evidence quality is heuristic, not calibrated certainty.")


def render_case_workspace(court, labels):
    records = list_cases(*court)
    left, right = st.columns([1,2])
    with left:
        query = st.text_input("Search filing reference, CNR or case type", key="workspace_search").strip().casefold()
        stages = sorted({c["stage"] for c in records})
        stage = st.selectbox("Workflow stage", ["All"]+stages, key="workspace_stage")
        matches = [c for c in records if (stage == "All" or c["stage"] == stage) and
                   query in " ".join(str(v or "") for v in (c.get("filing_reference"),c.get("cnr"),c.get("case_type"),labels.get(c.get("case_type"),""))).casefold()]
        st.caption(f"{len(matches)} matching records")
        if not matches:
            st.info("No matching cases.")
            return None
        by_id = {c["id"]:c for c in matches}
        selected = st.selectbox("Select case", list(by_id), format_func=lambda cid:by_id[cid]["filing_reference"], key="workspace_select")
    with right:
        c = by_id[selected]
        st.subheader(c["filing_reference"])
        st.caption(str(labels.get(c["case_type"],c["case_type"])))
        a,b = st.columns(2)
        a.metric("Stage", c["stage"].replace("_"," ").title())
        b.metric("Filed", c["filing_date"])
        st.write("CNR:", c.get("cnr") or "Not recorded")
        st.write("Source:", c.get("source") or "Not recorded")
        if st.button("Open full case workspace", type="primary", key="workspace_open"):
            return selected
    return None


def render_document(data, case_id):
    """Render pages server-side rather than embedding an active PDF document."""
    import pypdfium2 as pdfium
    st.subheader("Original filing")
    st.download_button("Download retained PDF", data, file_name=f"case-{case_id}.pdf", mime="application/pdf", key=f"pdf_dl_{case_id}")
    try:
        with pdfium.PdfDocument(data) as doc:
            page_index = st.number_input("Page", min_value=1, max_value=len(doc), value=1, key=f"pdf_page_{case_id}")
            with doc[int(page_index)-1] as page:
                bitmap = page.render(scale=1.3)
                try:
                    st.image(bitmap.to_pil().copy(), use_container_width=True)
                finally:
                    bitmap.close()
    except Exception:
        st.warning("Preview unavailable. Download the retained original to view it.")
