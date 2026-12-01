"""Use verified case codes even when generated parquet data is absent."""
from pathlib import Path
import pandas as pd
import json


def load_court_types(root, state_code, dist_code, court_no):
    root = Path(root)
    processed = root / "data" / "processed"
    labels = {}
    lookup = processed / "type_name_lookup.json"
    try:
        if lookup.exists():
            raw = json.loads(lookup.read_text(encoding="utf-8"))
            labels = {str(float(k)):v for k,v in raw.items() if isinstance(v,str) and v.strip()}
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    path = processed / "court_type_stats.parquet"
    if path.exists():
        try:
            rows = pd.read_parquet(path, filters=[
                ("state_code","=",int(state_code)),("dist_code","=",int(dist_code)),
                ("court_no","=",int(court_no))], columns=["type_name","type_name_s"])
            found = {str(float(code)):name for code,name in rows.itertuples(index=False,name=None)
                     if isinstance(name,str) and name.strip()}
            if found:
                return found
        except (OSError, ValueError, ImportError, KeyError):
            pass
    if (int(state_code),int(dist_code)) != (1,25):
        return {}
    evidence = root / "data" / "pune_historical_evidence.csv"
    try:
        rows = pd.read_csv(evidence, usecols=["court_no","type_name"])
        codes = sorted(rows.loc[rows.court_no==int(court_no),"type_name"].dropna().unique())
        return {str(float(code)):labels.get(str(float(code)),f"Recorded case type {code:g}") for code in codes}
    except (OSError, ValueError, KeyError, TypeError):
        return {}
