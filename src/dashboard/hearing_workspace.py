"""Hearing operations UI. All mutations use existing transactional store functions."""
from datetime import date, datetime, timedelta, time
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from src.case_store import list_cases
from src.case_planner import plan_queue, approve_proposal, TASK_DEFINITIONS
from src.resource_store import (list_bookings, list_resources, get_court_availability,
    list_blocked_periods, reschedule_case_task, complete_case_booking)
from src.dashboard.command_center import capacity_rows, plot, COLORS, KINDS


def task_groups(bookings):
    result={}
    for b in bookings:
        if b["case_id"] is None or b["task_type"] not in TASK_DEFINITIONS:
            continue
        key=(b["case_id"],b["task_type"],b["booking_date"],b["start_time"])
        result.setdefault(key,[]).append(b)
    return result


def render_hearing_workspace(court):
    now=datetime.now()
    today=now.date()
    cases={c["id"]:c for c in list_cases(*court)}
    resources=list_resources(*court)
    names={r["id"]:r["resource_name"] for r in resources}
    plans=plan_queue(*court)
    ready=sum(bool(p.proposed_date) and not p.bottleneck for p in plans.values())
    upcoming=list_bookings(*court,from_date=today.isoformat(),to_date=(today+timedelta(days=6)).isoformat())
    future=[b for b in upcoming if datetime.fromisoformat(b["booking_date"]+"T"+b["start_time"])>now]
    if msg:=st.session_state.pop("scheduler_message",None):
        st.success(msg)
    st.caption("HEARING OPERATIONS / RESOURCE-AWARE PLANNING · ADMINISTRATOR APPROVAL")
    for col,(label,value) in zip(st.columns(4),[("Ready queue",len(plans)),("Proposed slots",ready),
        ("Capacity blocked",len(plans)-ready),("Hearings next 7 days",sum(k[1]=="hearing" for k in task_groups(future)))]):
        col.metric(label,value)
    calendar,queue,move,completion=st.tabs(["Calendar & capacity","Approval queue","Reschedule","Task completion"])
    with calendar:
        a,b,c=st.columns(3)
        with a:
            view=st.radio("View",["Day","Week","Month"],index=1,horizontal=True,key="hear_view")
        with b:
            start=st.date_input("From date",value=today,key="hear_date")
        with c:
            kind=st.selectbox("Resource category",["All"]+list(KINDS),format_func=lambda v:KINDS.get(v,v),key="hear_kind")
        days={"Day":1,"Week":7,"Month":30}[view]
        end=start+timedelta(days=days-1)
        all_bookings=list_bookings(*court,from_date=start.isoformat(),to_date=end.isoformat())
        query=st.text_input("Find filing reference or resource",key="hear_query").strip().casefold()
        visible=[b for b in all_bookings if (kind=="All" or b["resource_type"]==kind) and query in
            (str(cases.get(b["case_id"],{}).get("filing_reference",""))+" "+b["resource_name"]).casefold()]
        if visible:
            df=pd.DataFrame(visible)
            df["Start"]=pd.to_datetime(df["booking_date"]+" "+df["start_time"])
            df["End"]=pd.to_datetime(df["booking_date"]+" "+df["end_time"])
            df["Lane"]=df["resource_type"].str.title()+" · "+df["resource_name"]
            df["Filing"]=df["case_id"].map(lambda cid:cases.get(cid,{}).get("filing_reference","Unlinked"))
            fig=px.timeline(df,x_start="Start",x_end="End",y="Lane",color="task_type",hover_data=["Filing"],
                color_discrete_sequence=COLORS)
            fig.update_yaxes(autorange="reversed")
            fig.update_xaxes(range=[pd.Timestamp(start),pd.Timestamp(end+timedelta(days=1))])
            plot(fig,"hearing_calendar",height=max(350,min(750,90+len(df.Lane.unique())*55)))
            st.dataframe(df[["Filing","Lane","booking_date","start_time","end_time","task_type"]],hide_index=True)
            st.download_button("Export displayed calendar",df[["Filing","Lane","booking_date","start_time","end_time","task_type"]].to_csv(index=False),"hearing-calendar.csv","text/csv",key="hear_export")
        else:
            st.info("No confirmed reservations match this calendar view.")
        st.subheader("Resource capacity")
        capacity=capacity_rows(start,days,get_court_availability(*court),all_bookings,list_blocked_periods(*court))
        if capacity:
            df=pd.DataFrame(capacity).groupby(["Date","Kind"])[["Capacity","Booked"]].sum().reset_index()
            df["Free hours"]=(df.Capacity-df.Booked)/60
            df["Booked hours"]=df.Booked/60
            for col,(k,label) in zip(st.columns(3),KINDS.items()):
                sub=df[df.Kind==k]
                cap=sub.Capacity.sum()
                col.metric(label,f"{sub.Booked.sum()/cap:.0%}" if cap else "—",help="Reserved minutes divided by rostered minutes")
            agg=df.groupby("Date")[["Free hours","Booked hours"]].sum().reset_index()
            plot(px.bar(agg,x="Date",y=["Booked hours","Free hours"],barmode="stack",color_discrete_sequence=COLORS),"hearing_capacity")
            st.caption("Aggregate resource-hours, not guaranteed compatible hearing slots.")
        else:
            st.info("No rostered availability for this date range.")
    with queue:
        st.caption("Proposals use earliest feasible shared slots in ready-queue order. Approval rechecks availability atomically.")
        search=st.text_input("Search pending filings",key="hear_queue_search").strip().casefold()
        state=st.selectbox("Proposal status",["All","Feasible","Blocked"],key="hear_queue_state")
        pending=[(cid,p) for cid,p in plans.items() if search in cases[cid]["filing_reference"].casefold() and
            (state=="All" or (state=="Feasible" and not p.bottleneck and p.proposed_date) or (state=="Blocked" and p.bottleneck))]
        if not pending:
            st.info("No proposals match the filters.")
        for cid,p in pending:
            with st.container(border=True):
                st.write(f"**{cases[cid]['filing_reference']} · {p.task_name}**")
                if p.bottleneck or not p.proposed_date:
                    st.warning(p.bottleneck or "No feasible slot.")
                else:
                    a,b,c=st.columns(3)
                    a.metric("Date",p.proposed_date)
                    b.metric("Time",f"{p.proposed_start}–{p.proposed_end}")
                    c.metric("Wait",f"{(date.fromisoformat(p.proposed_date)-today).days} days")
                    st.caption("Resources: "+", ".join(names.get(i,str(i)) for i in p.resource_ids))
                    if st.button("Approve reservation",type="primary",key=f"hear_approve_{cid}"):
                        ok,msg=approve_proposal(p)
                        if ok:
                            st.session_state["scheduler_message"]=msg
                            st.rerun()
                        st.error(msg)
    with move:
        st.caption("Move all resources together. The original booking remains if any conflict is detected.")
        horizon=list_bookings(*court,from_date=today.isoformat(),to_date=(today+timedelta(days=90)).isoformat())
        tasks={k:v for k,v in task_groups(horizon).items() if k[0] in cases and cases[k[0]]["stage"]==k[1]+"_scheduled"
            and datetime.fromisoformat(k[2]+"T"+k[3])>now}
        if tasks:
            selected=st.selectbox("Future reservation",sorted(tasks,key=lambda k:(k[2],k[3],k[0])),
                format_func=lambda k:f"{cases[k[0]]['filing_reference']} · {k[1]} · {k[2]} {k[3]}",key="hear_move_select")
            st.write("Reserved resources:",", ".join(b["resource_name"] for b in tasks[selected]))
            with st.form(f"hear_move_{selected[0]}_{selected[1]}_{selected[2]}_{selected[3]}"):
                a,b=st.columns(2)
                with a:
                    day=st.date_input("New date",value=date.fromisoformat(selected[2]),min_value=today)
                with b:
                    clock=st.time_input("New start",value=time.fromisoformat(selected[3]),step=900)
                if st.form_submit_button("Validate and reschedule",type="primary"):
                    ok,msg=reschedule_case_task(*selected,day.isoformat(),clock.strftime("%H:%M"))
                    if ok:
                        st.session_state["scheduler_message"]=msg
                        st.rerun()
                    st.error(msg)
        else:
            st.info("No movable confirmed reservations within the next 90 days.")
    with completion:
        scheduled=[(cid,c,task) for cid,c in cases.items() for task in TASK_DEFINITIONS if c["stage"]==task+"_scheduled"]
        if not scheduled:
            st.info("No scheduled tasks awaiting completion.")
        for cid,c,task in scheduled:
            with st.container(border=True):
                st.write(f"**{c['filing_reference']} · {TASK_DEFINITIONS[task]['name']}**")
                st.caption("Completion is allowed only after a confirmed reservation ends.")
                if st.button("Mark task completed",key=f"hear_complete_{cid}_{task}"):
                    if complete_case_booking(cid,task,TASK_DEFINITIONS[task]["next_stage"]):
                        st.session_state["scheduler_message"]="Task completed."
                        st.rerun()
                    st.warning("The booking has not ended, or the case stage changed.")
