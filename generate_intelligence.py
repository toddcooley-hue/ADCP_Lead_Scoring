"""Local outreach intelligence layer for ADCP Prospect Intent Lab.

Python 3.10+; no third-party dependency for local reports.
AI mode: pip install openai; set OPENAI_API_KEY in approved environment.
Run with --help for options. No transmission by default.
"""
from __future__ import annotations
import argparse
import csv
from collections import Counter
from datetime import date, timedelta
from html import escape
import json
import os
from pathlib import Path
import sys
import webbrowser

HERE = Path(__file__).resolve().parent
SEGMENTS = {
    "reactivated": ("Reactivated", "Review a personal reconnection; ask whether their plans have changed."),
    "accelerating": ("Accelerating engagement", "Offer a conversation or application assistance."),
    "recent_click": ("Recent or repeated click", "Review for a personalized follow-up; offer next steps."),
    "new_inquiry": ("New inquiry", "Review for introductory outreach and an invitation to connect."),
    "routine": ("Routine review", "Maintain ordinary outreach and support; verify current status."),
}
FIELDS = {"rank", "element_id", "as_of", "intended_term", "intent_tier", "reason",
          "days_since_click", "days_since_inquiry", "total_clicks", "clicks_7d",
          "clicks_14d", "clicks_30d", "status"}
# Fixed, broad groups only. Threshold is a conservative project choice, not a
# legal safe harbor. No exact counts, totals, IDs, terms or dates leave the machine.
MIN_GROUP = 20
MODEL_DEFAULT = "gpt-6.2-sol"

def num(value):
    if value is None or str(value).strip() == "":
        return None
    n = int(value)
    if n < 0:
        raise ValueError("Negative count or recency.")
    return n

def read_queue(path, day):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        if not FIELDS.issubset(set(reader.fieldnames or [])):
            raise ValueError("Queue schema does not match capture_snapshot.py.")
        rows = list(reader)
    ids, ranks = set(), set()
    for row in rows:
        if None in row or any(v is None for v in row.values()):
            raise ValueError("Incomplete queue row.")
        if not row["element_id"] or row["element_id"] in ids:
            raise ValueError("Missing or duplicate Element ID in queue.")
        if row["as_of"] != day.isoformat():
            raise ValueError("Queue date does not match requested report date.")
        for k in ("rank", "intent_tier", "days_since_click", "days_since_inquiry",
                  "total_clicks", "clicks_7d", "clicks_14d", "clicks_30d"):
            row[k] = num(row[k])
        if row["rank"] is None or row["rank"] < 1 or row["rank"] in ranks or row["intent_tier"] not in range(4):
            raise ValueError("Invalid queue tier or rank.")
        ids.add(row["element_id"]); ranks.add(row["rank"])
    return sorted(rows, key=lambda r:r["rank"])

def classify(rows, previous):
    prior = {r["element_id"]:r for r in previous}
    result = []
    for r in rows:
        row = dict(r)
        p = prior.get(row["element_id"])
        ca, ia = row["days_since_click"], row["days_since_inquiry"]
        c7, c14 = row["clicks_7d"], row["clicks_14d"]
        # Compare only consecutive dated queues. Missing history is not inactivity.
        reactivated = (p is not None and p["days_since_click"] is not None
                       and p["days_since_click"] >= 30 and ca is not None and ca <= 1
                       and p["total_clicks"] is not None and row["total_clicks"] is not None
                       and row["total_clicks"] > p["total_clicks"])
        accelerating = (c7 is not None and c14 is not None and c14 >= c7
                        and c7 >= 2 and c7 > c14-c7)
        if reactivated:
            seg = "reactivated"
            evidence = "New click after at least 30 days without a recorded click in yesterday's queue."
        elif accelerating:
            seg = "accelerating"
            evidence = f"{c7} clicks in the latest 7 days versus {c14-c7} in the preceding 7 days."
        elif row["intent_tier"] >= 2:
            seg = "recent_click"
            evidence = row["reason"]
        elif row["intent_tier"] == 1:
            seg = "new_inquiry"
            evidence = row["reason"]
        else:
            seg = "routine"
            evidence = row["reason"]
        row.update(segment=seg, evidence=evidence)
        result.append(row)
    # Preserve the original collector ranking; AI never assigns priority.
    return result

def payload_for(rows):
    counts = Counter(r["segment"] for r in rows)
    groups = []
    for key in SEGMENTS:
        n = counts[key]
        if n < MIN_GROUP:
            continue
        band = "20–49" if n < 50 else "50–99" if n < 100 else "100–249" if n < 250 else "250+"
        groups.append({"segment":key, "approximate_size_band":band})
    return {"context":"Accelerated degree-completion prospect outreach. Rule-based signals, not probabilities.",
            "groups":groups, "note":"Only broad eligible group size bands are shown; all other groups are unreported."}

def ai_prompt(payload, model):
    # This function receives ONLY the allowlisted aggregate payload.
    # No queue, identifiers, filenames, dates, or free-text CRM fields.
    if not payload["groups"]:
        raise ValueError("No segment meets the minimum reporting size.")
    from openai import OpenAI
    if not os.environ.get("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY is not set.")
    client = OpenAI(base_url="https://api.openai.com/v1", timeout=35, max_retries=0)
    response = client.responses.create(
        model=model, store=False, max_output_tokens=1200,
        instructions=(
            "You are an enrollment operations analyst. Interpret only the supplied coarse, non-identifying "
            "segment counts. Produce practical, respectful manual outreach recommendations. "
            "Do not invent exact counts, trends, conversion probabilities, causes, identities, or facts. "
            "Missing groups are unknown, not empty. Maintain ordinary service for every prospect; "
            "do not make admission decisions or automatically contact anyone. Return only JSON with "
            'keys "summary" (a short string) and "actions" (array of objects each with "segment" and '
            '"recommendation"). Use only supplied segment keys. Maximum 3 sentences for summary, '
            "one concise recommendation per supplied segment."
        ),
        input=json.dumps(payload, ensure_ascii=False),
    )
    return validate_brief(json.loads(response.output_text), payload)

def validate_brief(value, payload):
    allowed = {g["segment"] for g in payload["groups"]}
    if not isinstance(value, dict) or set(value) != {"summary","actions"}:
        raise ValueError("AI response failed validation.")
    summary = value["summary"]
    actions = value["actions"]
    if not isinstance(summary,str) or not summary.strip() or len(summary)>1200 or not isinstance(actions,list):
        raise ValueError("AI response failed validation.")
    result = {}
    for a in actions:
        if not isinstance(a,dict) or set(a)!={"segment","recommendation"}:
            raise ValueError("AI response failed validation.")
        k, text = a["segment"], a["recommendation"]
        if k not in allowed or k in result or not isinstance(text,str) or not text.strip() or len(text)>600:
            raise ValueError("AI response failed validation.")
        result[k]=text.strip()
    return {"summary":summary.strip(),"actions":result}

def get_brief(payload, report_day, report_dir, model):
    # One release per ISO week. Reuse cached brief on later daily reports
    # to reduce repeated disclosure. A failed/uncertain call is not retried.
    year, week, _ = report_day.isocalendar()
    cache = report_dir / f"ai_brief_{year}-W{week:02}.json"
    marker = cache.with_suffix(".attempted")
    if cache.exists():
        data = json.loads(cache.read_text(encoding="utf-8"))
        return data["brief"], f"AI briefing cached from {data['date']} (not refreshed today)."
    if marker.exists():
        raise ValueError("This week's AI request was already attempted; no repeat transmission.")
    if not payload["groups"]:
        raise ValueError("All segments are below the AI reporting threshold; no API call made.")
    if not os.environ.get("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY is not set; no API call made.")
    # Set marker before sending; never repeat when completion outcome is unknown.
    with marker.open("x", encoding="utf-8") as f:
        f.write("One optional aggregate request attempted.\n")
    brief = ai_prompt(payload, model)
    cache.write_text(json.dumps({"date":report_day.isoformat(),"brief":brief},ensure_ascii=False,indent=2),encoding="utf-8")
    return brief, f"AI-assisted briefing generated {report_day}; review before acting."

def local_summary(rows, prior_available):
    counts = Counter(r["segment"] for r in rows)
    priority = sum(r["intent_tier"] >= 2 for r in rows)
    total = len(rows)
    items = [f"{total:,} eligible or provisional prospect records are in the current outreach queue.",
             f"{priority:,} meet the collector's recent/repeat-click rule; review these alongside new inquiries."]
    if prior_available:
        items.append(f"{counts['reactivated']:,} meet the conservative consecutive-day reactivation rule.")
    else:
        items.append("No previous-day queue is available, so reactivation cannot be assessed.")
    if not any(r["clicks_7d"] is not None and r["clicks_14d"] is not None for r in rows):
        items.append("Rolling engagement comparison is not yet available; keep collecting snapshots.")
    else:
        items.append(f"{counts['accelerating']:,} meet the accelerating-engagement rule after excluding reactivated records.")
    return items

def e(value):
    return escape("—" if value is None or value == "" else str(value), quote=True)

CSS = """
:root{color-scheme:light;--ink:#23302d;--muted:#61746d;--paper:#f5f6f2;--card:#fff;--line:#dce3de;--accent:#1f6b56}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.55 system-ui,Segoe UI,sans-serif}
main{max-width:1260px;margin:auto;padding:35px 25px 60px}h1,h2,h3,p{margin-top:0}h1{font-size:clamp(27px,4vw,39px);letter-spacing:-.045em;margin-bottom:5px}h2{font-size:20px;letter-spacing:-.02em;margin-bottom:12px}h3{font-size:14px;margin-bottom:5px}
.eyebrow{font-size:12px;text-transform:uppercase;letter-spacing:.15em;color:var(--accent);font-weight:700}.muted{color:var(--muted);font-size:13px}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:19px;min-width:0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(166px,1fr));gap:12px;margin:20px 0}.metric{font-size:32px;font-weight:700;line-height:1.15;letter-spacing:-.04em}.label{color:var(--muted);font-size:13px}
section{margin-top:23px}.notice{padding:12px 15px;border:1px solid #dccbaa;background:#fcf6e9;border-radius:9px;font-size:13px;color:#5c4827}.segments{display:grid;grid-template-columns:repeat(auto-fit,minmax(245px,1fr));gap:12px}
.segment-num{font-size:23px;font-weight:650;color:var(--accent)}.brief{white-space:pre-wrap}.tablewrap{overflow:auto;border:1px solid var(--line);border-radius:10px;background:white}
table{border-collapse:collapse;width:100%;min-width:1050px}th,td{text-align:left;vertical-align:top;padding:10px 12px;border-bottom:1px solid #edf0eb}th{font-size:12px;color:var(--muted);background:#f1f4f1;position:sticky;top:0}td{font-size:13px}tr:last-child td{border-bottom:0}
.id{font:12px ui-monospace,Consolas,monospace;overflow-wrap:anywhere}.tag{display:inline-block;border-radius:6px;padding:2px 7px;background:#e7f2e9;color:#245840;font-weight:650;font-size:12px}
.controls{display:flex;flex-wrap:wrap;gap:12px;align-items:end;margin:12px 0}.controls label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--muted)}input,select{font:inherit;padding:8px;border:1px solid #b5c3ba;border-radius:6px;background:white;color:var(--ink)}
footer{margin-top:24px;color:var(--muted);font-size:12px}.demo{background:#e5eaf7;color:#294362;padding:10px 15px;border-radius:8px;margin-bottom:15px}
@media print{body{background:white}main{padding:0}.controls{display:none}.tablewrap{overflow:visible}table{min-width:0}.card{break-inside:avoid}}
"""
JS = """
const q=document.getElementById('search'),s=document.getElementById('segment'),t=document.getElementById('tier'),rows=[...document.querySelectorAll('tbody tr')],v=document.getElementById('visible');
function filter(){let n=0;for(const r of rows){const matches=(!q.value||r.textContent.toLowerCase().includes(q.value.toLowerCase().trim()))&&(!s.value||r.dataset.segment===s.value)&&(!t.value||r.dataset.tier===t.value);r.hidden=!matches;if(matches)n++}v.textContent=n+' of '+rows.length+' records shown'}
q.addEventListener('input',filter);s.addEventListener('change',filter);t.addEventListener('change',filter);filter();
"""
def render(rows, day, prior_available, brief=None, ai_note="AI disabled; no data transmitted.", demo=False):
    counts=Counter(r["segment"] for r in rows)
    high=sum(r["intent_tier"]>=2 for r in rows)
    provisional=sum("PROVISIONAL" in r["status"].upper() for r in rows)
    metrics=[("Queue records",len(rows)),("Recent/repeat click",high),
             ("Reactivated",counts["reactivated"] if prior_available else "Unavailable"),
             ("Accelerating",counts["accelerating"] if any(r["clicks_7d"] is not None and r["clicks_14d"] is not None for r in rows) else "Unavailable"),
             ("Provisional",provisional)]
    cards="".join(f'<div class="card"><div class="label">{e(label)}</div><div class="metric">{e(f"{value:,}" if isinstance(value,int) else value)}</div></div>' for label,value in metrics)
    summary="".join(f"<li>{e(x)}</li>" for x in local_summary(rows,prior_available))
    segcards=[]
    actions=(brief or {}).get("actions",{})
    for k,(label,action) in SEGMENTS.items():
        ai=f'<p class="muted"><strong>AI suggestion:</strong> {e(actions[k])}</p>' if k in actions else ""
        segcards.append(f'<div class="card"><h3>{e(label)}</h3><div class="segment-num">{counts[k]:,}</div><p>{e(action)}</p>{ai}</div>')
    table=[]
    for r in rows:
        k=r["segment"]
        table.append(f'<tr data-segment="{e(k)}" data-tier="{r["intent_tier"]}">'
          f'<td>{r["rank"]}</td><td class="id">{e(r["element_id"])}</td><td><span class="tag">Tier {r["intent_tier"]}</span></td>'
          f'<td>{e(SEGMENTS[k][0])}</td><td>{e(r["intended_term"])}</td><td>{e(r["evidence"])}</td>'
          f'<td>{e(r["days_since_click"])}</td><td>{e(r["total_clicks"])}</td><td>{e(r["clicks_7d"])}</td>'
          f'<td>{e(SEGMENTS[k][1])}</td><td>{e(r["status"])}</td></tr>')
    ai_content=f'<p class="brief">{e(brief["summary"])}</p>' if brief else '<p>No AI briefing is available. The local report remains fully functional.</p>'
    select_opts="".join(f'<option value="{e(k)}">{e(v[0])}</option>' for k,v in SEGMENTS.items())
    demo_banner='<div class="demo">SYNTHETIC DEMONSTRATION — all records and metrics are fictional.</div>' if demo else ""
    stale='<div class="notice">Historical report — verify the current CRM status before any follow-up.</div>' if day!=date.today() and not demo else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline';"><title>ADCP Outreach Intelligence</title><style>{CSS}</style></head>
    <body><main>{demo_banner}<div class="eyebrow">Enrollment operations / daily briefing</div><h1>ADCP Outreach Intelligence</h1><p class="muted">Snapshot: {e(day.isoformat())} · Local report · Observed intent, not predicted probability</p>
    {stale}<div class="notice">Internal use only. Verify program, stage, consent and recent contact history in the CRM. Prioritization does not determine admission or access to standard support.</div>
    <div class="grid">{cards}</div><section class="card"><h2>Today's operational summary</h2><ul>{summary}</ul></section>
    <section class="card"><h2>AI intelligence briefing</h2><p class="muted">{e(ai_note)}</p>{ai_content}</section>
    <section><h2>Outreach segments</h2><p class="muted">Mutually exclusive behavioral categories. Recommendations are suggestions for human review; original queue ranks are unchanged.</p><div class="segments">{''.join(segcards)}</div></section>
    <section><h2>Private outreach review queue</h2><div class="controls"><label>Search Element ID or text<input id="search" type="search" placeholder="Search locally"></label><label>Segment<select id="segment"><option value="">All segments</option>{select_opts}</select></label><label>Intent tier<select id="tier"><option value="">All tiers</option><option value="3">Tier 3</option><option value="2">Tier 2</option><option value="1">Tier 1</option><option value="0">Tier 0</option></select></label><span id="visible" class="muted" aria-live="polite"></span></div>
    <div class="tablewrap"><table><thead><tr><th>Rank</th><th>Element ID</th><th>Intent</th><th>Segment</th><th>Term</th><th>Evidence</th><th>Days since click</th><th>Total clicks</th><th>7d clicks</th><th>Suggested action</th><th>Review status</th></tr></thead><tbody>{''.join(table)}</tbody></table></div></section>
    <footer>No external assets or network calls from this HTML. Application starters are not included in the existing prospect queue. No identifiable record is sent to the AI service. Missing measures are not assumed to be zero. Confidential — keep outside public repositories.</footer></main><script>{JS}</script></body></html>"""

def demo_records(day):
    def record(i,tier,clickage,inqage,total,c7=None,c14=None):
        return {"rank":i,"element_id":f"DEMO-{i:03}","as_of":day.isoformat(),"intended_term":"Example term",
                "intent_tier":tier,"reason":{3:"Email click within 14 days",2:"At least 3 clicks; last within 30 days",1:"Inquiry within 14 days",0:"No recent observed intent signal"}[tier],
                "days_since_click":clickage,"days_since_inquiry":inqage,"total_clicks":total,
                "clicks_7d":c7,"clicks_14d":c14,"clicks_30d":None,"status":"Synthetic / verify permissions"}
    rows=[record(1,3,0,60,8,4,5),record(2,3,1,50,7,3,3),record(3,3,3,40,10,1,2),
          record(4,2,19,90,6),record(5,1,None,2,0),record(6,0,75,110,4)]
    prev=[dict(rows[0],days_since_click=42,total_clicks=4,as_of=(day-timedelta(days=1)).isoformat())]
    return rows,prev

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",type=Path,default=HERE/"config.json")
    parser.add_argument("--date",type=date.fromisoformat,default=date.today())
    parser.add_argument("--ai",action="store_true",help="Optional OpenAI briefing; requires institutional authorization")
    parser.add_argument("--approved-aggregate-sharing",action="store_true",help="Confirm institutional approval before optional API use")
    parser.add_argument("--preview-payload",action="store_true",help="Print the exact coarse aggregate payload; no API call")
    parser.add_argument("--model",default=os.environ.get("OPENAI_MODEL",MODEL_DEFAULT))
    parser.add_argument("--open",action="store_true",help="Open local HTML report")
    parser.add_argument("--demo",action="store_true",help="Generate synthetic demonstration; no AI API calls")
    args=parser.parse_args()
    if args.ai and (args.demo or args.preview_payload or not args.approved_aggregate_sharing or args.date!=date.today()):
        parser.error("AI mode requires explicit institutional approval, today's date, and no demo/preview flag.")
    if args.demo:
        raw,prev=demo_records(args.date)
        report_dir=HERE
        prior_available=True
    else:
        config=json.loads(args.config.read_text(encoding="utf-8"))
        report_dir=Path(config["private_data_dir"]).expanduser()/"reports"
        results=report_dir.parent/"results"
        raw=read_queue(results/f"INTERNAL_queue_{args.date}.csv",args.date)
        yesterday=args.date-timedelta(days=1)
        prior_path=results/f"INTERNAL_queue_{yesterday}.csv"
        prior_available=prior_path.exists()
        prev=read_queue(prior_path,yesterday) if prior_available else []
    rows=classify(raw,prev)
    payload=payload_for(rows)
    if args.preview_payload:
        print(json.dumps(payload,indent=2,ensure_ascii=False))
        return
    report_dir.mkdir(parents=True,exist_ok=True)
    brief=None
    ai_note="AI disabled; no data transmitted."
    if args.ai:
        try:
            brief,ai_note=get_brief(payload,args.date,report_dir,args.model)
        except Exception as exc:
            # Do not log exception contents (SDK errors may include request details).
            ai_note=f"AI briefing unavailable ({type(exc).__name__}); local summary retained. Check authorization, key, group size, or weekly request status."
            print(ai_note,file=sys.stderr)
    output=report_dir/("DEMO_outreach_report.html" if args.demo else f"outreach_report_{args.date}.html")
    output.write_text(render(rows,args.date,prior_available,brief,ai_note,args.demo),encoding="utf-8")
    print(f"Report generated: {output}")
    if args.open:
        webbrowser.open(output.resolve().as_uri())

if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,KeyError,csv.Error) as exc:
        print(f"Report stopped: {exc}",file=sys.stderr)
        sys.exit(1)
