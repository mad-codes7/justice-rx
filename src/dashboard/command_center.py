"""Advanced overview with real operational data, independently testable aggregations."""
import json
from datetime import date, timedelta
from math import isfinite
from collections import defaultdict
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from src.case_store import list_cases
from src.resource_store import list_bookings, list_resources, get_court_availability, list_blocked_periods

COLORS = ["#57c4bb", "#7299e4", "#e5b76f", "#e27e89", "#8094ac"]
KINDS = {"courtroom":"Courtrooms","staff":"Registry clerks","session":"Hearing sessions"}


def probability(case):
    try:
        f = json.loads(case.get("forecast_json") or "{}")
        p = f.get("delay_probability")
        return float(p) if f.get("available") and p is not None and isfinite(p) and 0 <= p <= 1 else None
    except (TypeError, ValueError, AttributeError):
        return None


def minute(value):
    h,m = map(int,value.split(":")[:2])
    return 60*h+m


def union_minutes(intervals):
    merged = []
    for a,b in sorted(intervals):
        if b <= a:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(b,merged[-1][1])
        else:
            merged.append([a,b])
    return sum(b-a for a,b in merged)


def capacity_rows(start, days, availability, bookings, blocks):
    """Booked minutes intersecting available roster, excluding blocked days."""
    result = []
    for offset in range(days):
        day = start+timedelta(days=offset)
        iso = day.isoformat()
        roster = defaultdict(list)
        kinds = {}
        for a in availability:
            rid = a["resource_id"]
            if a["day_of_week"] != day.weekday() or any(
                p["start_date"] <= iso <= p["end_date"] and p["resource_id"] in (None,rid) for p in blocks):
                continue
            kinds[rid] = a["resource_type"]
            roster[rid].append((minute(a["start_time"]),minute(a["end_time"])))
        for rid, intervals in roster.items():
            reserved = [(minute(b["start_time"]),minute(b["end_time"])) for b in bookings
                        if b["resource_id"]==rid and b["booking_date"]==iso]
            intersections = [(max(a,c),min(b,d)) for a,b in intervals for c,d in reserved]
            result.append({"Date":iso,"Kind":kinds[rid],"Capacity":union_minutes(intervals),
                           "Booked":union_minutes(intersections)})
    return result


def plot(fig,key,height=300):
    fig.update_layout(template="plotly_dark",paper_bgcolor="#182639",plot_bgcolor="#182639",
        colorway=COLORS,font=dict(color="#c9d9e8",size=12),margin=dict(l=20,r=20,t=36,b=25),
        height=height,legend=dict(orientation="h",y=-.18),legend_title_text="")
    fig.update_xaxes(gridcolor="#304155",automargin=True)
    fig.update_yaxes(gridcolor="#304155",automargin=True)
    st.plotly_chart(fig,key=key,config={"displaylogo":False,"responsive":True,"scrollZoom":False})


def render_command_center(court):
    today = date.today()
    cases = list_cases(*court)
    resources = list_resources(*court)
    st.caption("OPERATIONS / LIVE DATABASE SNAPSHOT · "+today.strftime("%d %B %Y"))
    f1,f2 = st.columns(2)
    with f1:
        window = st.selectbox("Historical activity window", [30,90,180,365],index=1,format_func=lambda n:f"Last {n} days",key="bento_window")
    with f2:
        horizon = st.selectbox("Upcoming schedule", [7,14,30],format_func=lambda n:f"Next {n} days",key="bento_horizon")
    start = today-timedelta(days=window-1)
    previous = start-timedelta(days=window)
    end = today+timedelta(days=horizon-1)
    bookings = list_bookings(*court,from_date=today.isoformat(),to_date=end.isoformat())
    active = [c for c in cases if c["stage"] not in ("disposed","transferred")]
    closed = [c for c in cases if c["stage"]=="disposed"]
    probs = [(c,probability(c)) for c in active]
    known = [(c,p) for c,p in probs if p is not None]
    def count_between(items,field,lo,hi):
        return sum(bool(c.get(field)) and lo.isoformat() <= c[field][:10] <= hi.isoformat() for c in items)
    filed = count_between(cases,"filing_date",start,today)
    prior_filed = count_between(cases,"filing_date",previous,start-timedelta(days=1))
    disposed = count_between(closed,"completed_at",start,today)
    prior_disposed = count_between(closed,"completed_at",previous,start-timedelta(days=1))
    hearings = {(b["case_id"],b["booking_date"],b["start_time"]) for b in bookings if b["task_type"]=="hearing"}
    ages = [(today-date.fromisoformat(c["filing_date"])).days for c in active]
    high = sum(p>=.5 for _,p in known)
    cards = [("Total filings",len(cases),None),("Active cases",len(active),None),
             ("Filings in period",filed,filed-prior_filed),("Disposals in period",disposed,disposed-prior_disposed),
             ("Upcoming hearings",len(hearings),None),("Mean active age",f"{sum(ages)/len(ages):.0f} d" if ages else "—",None),
             ("High risk (≥50%)",high if known else "—",None),("Forecast coverage",f"{len(known)}/{len(active)}",None)]
    for offset in (0,4):
        for col,(label,value,delta) in zip(st.columns(4),cards[offset:offset+4]):
            col.metric(label,value,delta=delta,delta_color="off",help="Delta compares equal prior period where shown.")
    st.markdown("### Operational intelligence")
    left,right = st.columns([2,1])
    with left:
        with st.container(border=True):
            st.subheader("Filings vs disposals")
            dates = pd.date_range(start,today,freq="D")
            series = pd.DataFrame({"Date":dates,"Filings":0,"Disposals":0}).set_index("Date")
            for items,field,name in ((cases,"filing_date","Filings"),(closed,"completed_at","Disposals")):
                for c in items:
                    if c.get(field):
                        d = pd.Timestamp(c[field][:10])
                        if d in series.index:
                            series.loc[d,name]+=1
            freq = "W" if window <= 90 else pd.offsets.MonthEnd()
            series = series.resample(freq).sum().reset_index()
            fig = go.Figure()
            fig.add_scatter(x=series.Date,y=series.Filings,name="Filings",mode="lines+markers",fill="tozeroy",line=dict(color=COLORS[0]))
            fig.add_scatter(x=series.Date,y=series.Disposals,name="Disposals",mode="lines+markers",line=dict(color=COLORS[1]))
            plot(fig,"bento_flow")
            st.caption("Filing and recorded disposal dates; current court only.")
    with right:
        with st.container(border=True):
            st.subheader("Active risk profile")
            low = sum(p<.25 for _,p in known)
            medium = sum(.25<=p<.5 for _,p in known)
            counts = [low,medium,high,len(active)-len(known)]
            if active:
                fig = go.Figure(go.Pie(labels=["Low <25%","Moderate 25–49%","High ≥50%","Unavailable"],values=counts,hole=.72,
                    marker_colors=[COLORS[0],COLORS[2],COLORS[3],COLORS[4]],textinfo="none"))
                fig.add_annotation(text=str(len(active)),showarrow=False,font_size=26)
                plot(fig,"bento_risk")
            else:
                st.info("No active cases.")
    left,right = st.columns([2,1])
    with left:
        with st.container(border=True):
            st.subheader("Action center")
            attention=[]
            for c,p in probs:
                if c["stage"] in ("registered","scrutinized") or p is None or p>=.5:
                    reasons=[]
                    if c["stage"]=="registered": reasons.append("Scrutiny required")
                    if c["stage"]=="scrutinized": reasons.append("Hearing required")
                    if p is None: reasons.append("Forecast unavailable")
                    elif p>=.5: reasons.append("Review delay risk")
                    attention.append({"Filing":c["filing_reference"],"Filed":c["filing_date"],"Action":" · ".join(reasons),"Risk":p})
            if attention:
                df=pd.DataFrame(attention).sort_values(["Filed","Filing"])
                st.dataframe(df,hide_index=True,column_config={"Risk":st.column_config.ProgressColumn("Delay risk",min_value=0,max_value=1,format="%.2f")})
                st.download_button("Export action queue",df.to_csv(index=False),"action-queue.csv","text/csv",key="bento_export")
                if st.button("Open scheduling workspace",key="bento_scheduler"):
                    st.session_state["workspace_destination"]="Scheduler"
                    st.rerun()
            else:
                st.success("No cases matching the action criteria.")
    with right:
        with st.container(border=True):
            st.subheader("Resource load")
            rows = capacity_rows(today,horizon,get_court_availability(*court),bookings,list_blocked_periods(*court))
            for kind,label in KINDS.items():
                cap=sum(r["Capacity"] for r in rows if r["Kind"]==kind)
                used=sum(r["Booked"] for r in rows if r["Kind"]==kind)
                st.write(label)
                if cap:
                    st.progress(min(1,used/cap),text=f"{used/cap:.0%} · {used/60:g}/{cap/60:g} hours")
                else:
                    st.caption("No available roster hours")
            st.caption("Reserved / rostered minutes, excluding blocked days. Not actual attendance.")
    left,right=st.columns([1,2])
    with left:
        with st.container(border=True):
            st.subheader("Workflow stages")
            if cases:
                stage=pd.Series([c["stage"].replace("_"," ").title() for c in cases]).value_counts().rename_axis("Stage").reset_index(name="Cases")
                plot(px.bar(stage,x="Cases",y="Stage",orientation="h"),"bento_stages")
            else:
                st.info("No filings recorded.")
    with right:
        with st.container(border=True):
            st.subheader("Upcoming hearings")
            if hearings:
                refs={c["id"]:c["filing_reference"] for c in cases}
                schedule=pd.DataFrame([{"Filing":refs.get(cid,"Unlinked"),"Date":day,"Start":clock} for cid,day,clock in sorted(hearings,key=lambda t:(t[1],t[2],str(t[0])))])
                st.dataframe(schedule,hide_index=True)
            else:
                st.info("No confirmed hearings in selected range.")
    with st.expander("Detailed case-type and forecast analytics"):
        if cases:
            types=pd.Series([c["case_type"] for c in cases]).value_counts().head(10).rename_axis("Type code").reset_index(name="Cases")
            plot(px.bar(types,x="Type code",y="Cases"),"bento_types")
        if known:
            plot(px.histogram(x=[p for _,p in known],nbins=10,range_x=[0,1],labels={"x":"Delay probability"}),"bento_hist")
    render_deep_intelligence(court, cases, active, closed, probs, rows, today, start, horizon, filed, disposed)
    st.caption("All figures are derived from local court records and stored forecasts; no synthetic statistics.")


def render_deep_intelligence(court, cases, active, closed, probs, capacity, today, start, horizon, filed, disposed):
    st.markdown("### Strategic intelligence")
    clearance = disposed/filed if filed else None
    valid_durations = [(date.fromisoformat(c["completed_at"][:10])-date.fromisoformat(c["filing_date"])).days
                       for c in closed if c.get("completed_at") and start.isoformat() <= c["completed_at"][:10] <= today.isoformat()]
    valid_durations = [d for d in valid_durations if d>=0]
    ages = [(today-date.fromisoformat(c["filing_date"])).days for c in active]
    for col,(label,value) in zip(st.columns(4),[
        ("Period clearance ratio",f"{clearance:.0%}" if clearance is not None else "—"),
        ("Net filing pressure",f"{filed-disposed:+d}"),
        ("Median completed duration",f"{pd.Series(valid_durations).median():.0f} d" if valid_durations else "—"),
        ("Active older than 2 years",sum(d>730 for d in ages))]):
        col.metric(label,value)
    st.caption("Clearance ratio = recorded disposals / filings during the selected period; net pressure excludes transfers.")
    left,right=st.columns([1,2])
    with left:
        with st.container(border=True):
            st.subheader("Backlog age profile")
            bands=["0–90 days","91–180 days","181–365 days","366–730 days","Over 730 days"]
            counts=[sum(d<=90 for d in ages),sum(90<d<=180 for d in ages),sum(180<d<=365 for d in ages),sum(365<d<=730 for d in ages),sum(d>730 for d in ages)]
            if ages:
                fig=go.Figure(go.Bar(x=counts,y=bands,orientation="h",marker_color=COLORS))
                fig.update_yaxes(autorange="reversed")
                plot(fig,"deep_age")
            else:
                st.info("No active filings.")
    with right:
        with st.container(border=True):
            st.subheader("Capacity pressure heatmap")
            if capacity:
                grouped=pd.DataFrame(capacity).groupby(["Kind","Date"])[["Booked","Capacity"]].sum()
                load=(grouped.Booked/grouped.Capacity.replace(0,float("nan"))*100).unstack("Date")
                days=[(today+timedelta(days=i)).isoformat() for i in range(horizon)]
                load=load.reindex(index=list(KINDS),columns=days)
                fig=go.Figure(go.Heatmap(z=load.to_numpy(),x=days,y=[KINDS[k] for k in load.index],
                    zmin=0,zmax=100,colorscale=[[0,"#23364c"],[.5,"#57c4bb"],[.8,"#e5b76f"],[1,"#e27e89"]],
                    colorbar=dict(title="%"),hovertemplate="%{y}<br>%{x}<br>%{z:.0f}% booked<extra></extra>"))
                plot(fig,"deep_heatmap")
                st.caption("Blank cells indicate no rostered capacity, not zero utilization.")
            else:
                st.info("Configure resource rosters to calculate daily load.")
    with st.container(border=True):
        st.subheader("Case intelligence explorer")
        st.caption("Filter current active records and open a case directly.")
        a,b,c=st.columns([2,1,1])
        with a:
            query=st.text_input("Search reference or CNR",key="deep_query").strip().casefold()
        with b:
            risk=st.selectbox("Risk band",["All","High","Moderate","Low","Unavailable"],key="deep_risk")
        with c:
            stage=st.selectbox("Stage",["All"]+sorted({c["stage"] for c in active}),key="deep_stage")
        matches=[]
        for record,p in probs:
            band="Unavailable" if p is None else "High" if p>=.5 else "Moderate" if p>=.25 else "Low"
            if risk!="All" and band!=risk or stage!="All" and record["stage"]!=stage:
                continue
            if query not in (str(record.get("filing_reference") or "")+" "+str(record.get("cnr") or "")).casefold():
                continue
            matches.append({"ID":record["id"],"Reference":record["filing_reference"],"Stage":record["stage"],
                "Age (days)":(today-date.fromisoformat(record["filing_date"])).days,"Risk band":band,"Delay risk %":round(p*100,1) if p is not None else None})
        if matches:
            frame=pd.DataFrame(matches).sort_values("Age (days)",ascending=False)
            st.dataframe(frame.drop(columns="ID"),hide_index=True)
            lookup=dict(zip(frame.ID,frame.Reference))
            selected=st.selectbox("Inspect case",list(lookup),format_func=lookup.get,key="deep_case")
            if st.button("Open selected case",type="primary",key="deep_open"):
                sc,dc,cn=court
                st.session_state[f"registered_case_{sc}_{dc}_{cn}"]=selected
                st.session_state["workspace_destination"]="Cases"
                if "ov_court" in st.session_state:
                    st.session_state["case_register_court"]=st.session_state["ov_court"]
                st.rerun()
            st.download_button("Export filtered records",frame.drop(columns="ID").to_csv(index=False),"case-intelligence.csv","text/csv",key="deep_export")
        else:
            st.info("No cases match these filters.")
    with st.container(border=True):
        st.subheader("Capacity scenario")
        st.caption("Illustrative workload arithmetic, not a disposal forecast. Existing reservations are not changed.")
        total_staff=sum(r["Capacity"] for r in capacity if r["Kind"]=="staff")
        total_room=sum(r["Capacity"] for r in capacity if r["Kind"]=="courtroom")
        total_session=sum(r["Capacity"] for r in capacity if r["Kind"]=="session")
        booked_staff=sum(r["Booked"] for r in capacity if r["Kind"]=="staff")
        booked_room=sum(r["Booked"] for r in capacity if r["Kind"]=="courtroom")
        booked_session=sum(r["Booked"] for r in capacity if r["Kind"]=="session")
        extra=st.slider("Additional compatible hearing hours per working day",0,8,0,key="deep_scenario")
        working=sum((today+timedelta(days=i)).weekday()<5 for i in range(horizon))
        baseline=min(max(0,total_room-booked_room),max(0,total_session-booked_session))//60
        proposed=baseline+extra*working
        a,b,c=st.columns(3)
        a.metric("Free scrutiny equivalents",max(0,total_staff-booked_staff)//30)
        b.metric("Hearing capacity upper bound",baseline)
        c.metric("Scenario upper bound",proposed,delta=proposed-baseline,delta_color="off")
        st.caption("60-minute hearings and 30-minute scrutiny tasks. Aggregate upper bounds do not establish matching time slots or judge availability; use the scheduler for feasible reservations.")
