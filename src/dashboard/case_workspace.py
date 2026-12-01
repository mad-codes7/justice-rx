"""Case management workspace for existing court records."""
from datetime import date
import pandas as pd
import streamlit as st
from src.case_store import list_cases, get_case
from src.resource_store import case_booking_history
from src.dashboard.command_center import probability


def risk_band(p):
    return "Unavailable" if p is None else "High" if p >= .5 else "Moderate" if p >= .25 else "Low"


def case_rows(records, labels, today):
    result = []
    for c in records:
        p = probability(c)
        result.append({"ID":c["id"],"Reference":c["filing_reference"],"CNR":c.get("cnr") or "",
            "Type":str(labels.get(c["case_type"],c["case_type"])), "Stage":c["stage"],
            "Filed":c["filing_date"],"Age":(today-date.fromisoformat(c["filing_date"])).days,
            "Risk":risk_band(p),"Probability":p,"Source":c.get("source") or "Unknown"})
    return result


def filter_rows(rows, query="", stage="All", risk="All", category="All", source="All"):
    query=query.strip().casefold()
    return [r for r in rows if (stage=="All" or r["Stage"]==stage)
            and (risk=="All" or r["Risk"]==risk)
            and (category=="All" or r["Type"]==category)
            and (source=="All" or r["Source"]==source)
            and query in " ".join(str(r[k]) for k in ("Reference","CNR","Type")).casefold()]


def render_workspace(court, labels):
    from src.dashboard.operational_extensions import render_document
    records=list_cases(*court)
    rows=case_rows(records,labels,date.today())
    scope="_".join(map(str,court))
    def key(name): return f"workbench_{scope}_{name}"
    st.caption("CASE REGISTRY / SEARCH · REVIEW · ACT")
    active=[r for r in rows if r["Stage"] not in ("disposed","transferred")]
    for col,(name,value) in zip(st.columns(4),[
        ("All records",len(rows)),("Open cases",len(active)),
        ("Awaiting allocation",sum(r["Stage"] in ("registered","scrutinized") for r in active)),
        ("Forecast review",sum(r["Risk"] in ("High","Unavailable") for r in active))]):
        col.metric(name,value)
    if not rows:
        st.info("No registered cases. Use the filing intake to create a record.")
        return None
    left,right=st.columns([2,3])
    with left:
        with st.container(border=True):
            st.subheader("Case directory")
            query=st.text_input("Search reference, CNR or type",key=key("query"))
            x,y=st.columns(2)
            with x:
                stage=st.selectbox("Stage",["All"]+sorted({r["Stage"] for r in rows}),key=key("stage"),
                    format_func=lambda v:v.replace("_"," ").title())
            with y:
                risk=st.selectbox("Risk",["All","High","Moderate","Low","Unavailable"],key=key("risk"))
            with st.expander("Additional filters"):
                category=st.selectbox("Case category",["All"]+sorted({r["Type"] for r in rows}),key=key("type"))
                source=st.selectbox("Intake source",["All"]+sorted({r["Source"] for r in rows}),key=key("source"))
            sort=st.selectbox("Sort records",["Newest filing","Oldest filing","Highest predicted risk"],key=key("sort"))
            matches=filter_rows(rows,query,stage,risk,category,source)
            if sort=="Highest predicted risk":
                matches.sort(key=lambda r:(r["Probability"] is not None,r["Probability"] or 0),reverse=True)
            else:
                matches.sort(key=lambda r:(r["Filed"],r["ID"]),reverse=sort=="Newest filing")
            st.caption(f"{len(matches)} of {len(rows)} records")
            if not matches:
                st.info("No matching records. Adjust the search or filters.")
                return None
            frame=pd.DataFrame(matches)
            st.dataframe(frame[["Reference","Stage","Filed","Risk"]],hide_index=True,height=310)
            lookup={r["ID"]:r for r in matches}
            selected=st.selectbox("Preview record",list(lookup),format_func=lambda cid:f"{lookup[cid]['Reference']} · {lookup[cid]['Risk']}",key=key("selected"))
            st.download_button("Export filtered register",frame.drop(columns="ID").to_csv(index=False),"case-register.csv","text/csv",key=key("export"))
    with right:
        with st.container(border=True):
            item=lookup[selected]
            st.subheader(item["Reference"])
            st.caption(item["Type"]+" · "+item["Stage"].replace("_"," ").title())
            a,b,c=st.columns(3)
            a.metric("Days since filing",item["Age"])
            b.metric("Delay risk",f"{item['Probability']:.1%}" if item["Probability"] is not None else "—")
            c.metric("Filed",item["Filed"])
            if st.button("Open complete case record",type="primary",key=key("open")):
                return selected
            overview,history,document=st.tabs(["Case summary","Booking history","Document"])
            with overview:
                st.write("CNR:",item["CNR"] or "Not recorded")
                st.write("Intake source:",item["Source"])
                st.write("Risk band:",item["Risk"])
                stage=item["Stage"]
                next_action={"registered":"Review and allocate scrutiny","scrutiny_scheduled":"Complete scrutiny after its confirmed slot",
                    "scrutinized":"Allocate a hearing","hearing_scheduled":"Complete hearing after its confirmed slot",
                    "heard":"Review for disposal","disposed":"Closed record","transferred":"Transferred record"}.get(stage,"Review record")
                st.info(next_action)
                if stage in ("registered","scrutinized","scrutiny_scheduled","hearing_scheduled"):
                    if st.button("Go to hearing scheduler",key=key("scheduler")):
                        st.session_state["workspace_destination"]="Scheduler"
                        st.rerun()
            with history:
                bookings=case_booking_history(selected)
                if bookings:
                    st.dataframe(pd.DataFrame(bookings)[["task_type","resource_name","booking_date","start_time","end_time","status"]],hide_index=True)
                else:
                    st.caption("No recorded reservations.")
            with document:
                if st.checkbox("Load retained PDF preview",key=key(f"pdf_{selected}")):
                    record=get_case(selected)
                    if record and record.get("document_pdf"):
                        render_document(record["document_pdf"],selected)
                    else:
                        st.info("No original PDF retained for this case.")
                else:
                    st.caption("Load the document only when needed to reduce rendering time.")
    return None
