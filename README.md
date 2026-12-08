# ADCP Prospect Intent Lab

## Start today (Windows, PowerShell)
The setup script creates this local repository and a **separate private data
directory**. The source is Todd's synced Dropbox CSV; Dropbox and Element451
must already deliver a fresh export. Do not move or delete the original.

From the project directory, run:

    py capture_snapshot.py

The capture tool uses Python 3.10+ only (no pip installs). It creates a dated,
pseudonymized CSV and a local internal outreach review queue with Element IDs.
These are sensitive institutional records even when pseudonymized. Store only
on institution-approved, access-controlled storage. Do not sync these files
to a public repository, personal cloud, or GitHub. No source CSV is modified.

Set the computer timezone to Eastern; run after the daily export has finished.
The script rejects a non-today file modification date, malformed CSV, duplicate
IDs, future event dates, and major loss of previously tracked IDs. Fresh mtime
is a heuristic, not proof of a successful export. Check export logs and counts.
It does not backdate snapshots or replay a current file as historical data.
Repeat same-day runs do not overwrite the snapshot or queue. If a disk error
leaves a partial file, inspect and recover manually before the next run.

## Export schema
The script recognizes your previous ML adcp.csv headers, including "Unnamed: 0"
as an ID alias. Required:
- Element ID
- Active Major - Calculated
- Application Start Date
- Application Submitted Date *
- Admitted Date
- Deposited Date
- Total Email Clicks - Calculated
- Date of Last Email Click - Calculated

Add **Intended Major, Active Funnel Stage - Calculated, Date of Inquiry,
Withdrawn Date**, and optionally Intended Term. Without the four additional
fields, the capture still works but outreach is provisional and no records
qualify as verified training anchors. Verify prospect stage, program, term,
withdrawal, contact permissions and previous communications in Element451.
A blank milestone is not necessarily proof it never occurred. Do not use
these lists to decide admission or deny standard support.

Export all accelerated records, across all funnel stages, AND retain tracked
IDs after conversion/program change if possible. If the file includes the
whole institutional database, the snapshot keeps only ADCP or previously
tracked IDs; unrelated rows and DOB/ZIP/names are not saved. Missing follow-up
records are unknown, not negative outcomes.

## Daily files
Your private directory contains:
- hash_key.txt: stable random secret. Keep private and safely backed up.
- snapshots/snapshot_YYYY-MM-DD.csv: one row per tracked person per capture;
  pseudonymous key, snapshot date, eligibility, limited milestones and
  permitted engagement features.
- results/INTERNAL_queue_YYYY-MM-DD.csv: CRM Element IDs, observed-intent
  tiers, click recency, counts, and verification reminder.

Tier 3: click in last 14 days; tier 2: >=3 clicks and last click within 30 days;
tier 1: inquiry within 14 days; tier 0: remaining candidates. This is a simple
rule for manual outreach review, not a predictive score. Everyone still gets
ordinary access to support.

The 7/14/30-day click columns use differences between actual archived totals at
the exact two dates. They remain blank when the baseline or counts are missing
or a known reset occurs. Gaps and undocumented resets could still affect
accuracy; the differences are not individual event logs.

## Schedule on Windows
In Task Scheduler, create a daily task to run shortly AFTER Dropbox normally
finishes syncing your export. Use "Run only when user is logged on" if Dropbox
sync needs your interactive session. Choose not to start a new instance if a
prior run is still active. Program/script: the real path of python.exe
(find with `py -c "import sys; print(sys.executable)"`).
Add arguments: the quoted full path of capture_snapshot.py.
Start in: the full project directory (no quotes).
Test once manually and review the output and Task Scheduler last-run result.
No scheduled task is installed by the bootstrap.

## ML experiment in R — after enough prospective data accumulate
Install R 4.2+ and the R packages tidymodels, lubridate, glmnet, rpart:

    install.packages(c("tidymodels","lubridate","glmnet","rpart"))

Use the private data directory shown by setup and real chronological
boundaries chosen in advance:

    Rscript train_model.R "C:\path\to\ADCP_Lead_Scoring_private" YYYY-MM-DD YYYY-MM-DD

The first date begins validation and the second begins untouched testing.
Training uses one first verified eligible anchor per person, a 30-day outcome
window and actual follow-up snapshots before the next split. Compare ridge
logistic regression and shallow tree against the observed-intent rule and a
constant baseline. Metrics include precision, recall, PR/ROC AUC, Brier and
calibration, and top-quintile lift. A candidate is emitted only after a
preliminary gate. The script stops until at least 50/20/20 starts and
100/50/50 non-starts in the three folds; this may take many months.
The initial model uses current click/inquiry recency/count only; the rolling
click features are archived for a later repeated-landmark model. The first
verified-anchor design does not validate repeated daily scoring for older
prospects. No production scoring is installed, no model is trained at setup,
and this R script hasn't been executed in the authoring environment.
The person-level start date may not prove an ADCP-specific application.
Review uncertainty, fairness, calibration, and temporal drift before piloting.
Propensity is not causal outreach benefit; keep standard service for all.
Do not tune repeatedly on the same test.

## Public portfolio
Only publish code, synthetic test fixtures, documentation and institutionally
approved aggregate results. No student data, pseudonymous IDs, local
configuration, secrets, queues or fitted models. Git is initialized locally
only if available; no GitHub remote is created or pushed.
