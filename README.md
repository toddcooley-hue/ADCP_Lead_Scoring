# ADCP Prospect Intent Lab

**Enrollment analytics · Behavioral feature engineering · Predictive modeling**

A longitudinal analytics project exploring how engagement data can support timely, more informed outreach to prospective students in accelerated degree-completion programs (ADCP).

The project combines a Python data collection pipeline with an R-based classification experiment to investigate a practical question:

> Can recent engagement signals help identify prospects who are likely to begin an application within the next 30 days?

**Project status:** Snapshot collection and rule-based prioritization are implemented. The machine learning experiment is designed for prospective evaluation once sufficient mature outcomes are available. No predictive performance or production deployment is claimed.

## The problem

Admissions teams manage large prospect populations with limited time for individual follow-up. CRM exports often provide cumulative engagement counts and a last-interaction date, rather than complete event histories. Using those current values to predict past conversions introduces temporal data leakage.

This project addresses that limitation by capturing dated snapshots and constructing features from information actually available at each prediction point. A transparent outreach rule provides immediate operational utility and a benchmark for subsequent models.

## Architecture

```mermaid
flowchart TD
    A[Scheduled CRM export] --> B[Python snapshot collector]
    B --> C[Private longitudinal dataset]
    C --> D[Behavioral feature engineering]
    D --> E[R / tidymodels classification]
    E --> F[Chronological evaluation]
    B --> G[Rule-based outreach review]
```

| Component | Technology | Purpose |
|---|---|---|
| Data ingestion | Python, CSV | Read scheduled CRM exports without modifying the source |
| Data validation | Python standard library | Check freshness, schema, duplicate identifiers and record continuity |
| Feature engineering | Python | Measure engagement recency, cumulative clicks and changes over time |
| Predictive modeling | R, tidymodels | Compare regularized logistic regression and decision trees |
| Evaluation | yardstick / tidymodels | Assess discrimination, calibration and operational lift |
| Automation | Windows Task Scheduler | Support repeatable daily collection |

## Repository structure

```text
.
├── capture_snapshot.py    # Read-only ingestion and feature extraction
├── train_model.R          # Chronological classification experiment
├── test_capture.py        # Synthetic-data tests
├── .gitignore             # Excludes data, configuration and model artifacts
└── README.md
```

A separate, access-controlled directory holds daily snapshots, internal review queues, evaluation outputs and a private identifier-hashing key. These files are not included in the repository.

## Data and feature engineering

The source is an authorized, scheduled Element451 CRM CSV export. The collection pipeline uses stable pseudonymous identifiers to follow records across dates, preserving tracked prospects after conversion or a program change when the source export permits.

| Feature | Description |
|---|---|
| Inquiry recency | Days since the recorded inquiry |
| Click recency | Days since the most recent email click |
| Cumulative clicks | Recorded total email clicks at the snapshot date |
| 7-, 14- and 30-day click changes | Differences between cumulative counts at exact historical endpoints |
| Missingness indicators | Explicit flags for unavailable model inputs |

Rolling click changes are left missing if the exact baseline or required count is unavailable, or a counter reset is detected. These changes approximate engagement over time; they are not individual interaction events. The initial classification models use inquiry and click recency, cumulative clicks and their missingness indicators. Rolling features are collected for a subsequent model iteration.

### Export schema

The collector accepts the following Element451 fields (including `Unnamed: 0` as a legacy identifier alias):

| Required for capture | Additional fields for verified training eligibility |
|---|---|
| Element ID | Intended Major |
| Active Major - Calculated | Active Funnel Stage - Calculated |
| Application Start Date | Date of Inquiry |
| Application Submitted Date * | Withdrawn Date |
| Admitted Date | |
| Deposited Date | |
| Total Email Clicks - Calculated | |
| Date of Last Email Click - Calculated | |

`Intended Term` is optional and may be retained in the private outreach queue for manual review. It is not an initial model predictor.

Exports should retain records at all funnel stages, including previously tracked records after conversion. Missing follow-up records are treated as unknown outcomes, not non-conversions. Capture can proceed with the minimum schema, but training eligibility is unverified without the additional fields. Date of birth, ZIP code, names and other unnecessary personal attributes are not retained in analytical snapshots.

## Current baseline: observed intent

Before fitting a predictive model, the collector generates a transparent, rule-based outreach queue. Tiers are mutually exclusive, applied in descending order.

| Tier | Observed signal |
|---|---|
| 3 | Email click within the past 14 days |
| 2 | At least three cumulative clicks, with the last click within 30 days |
| 1 | Inquiry within 14 days |
| 0 | No recent signal under the preceding rules |

These tiers describe observed engagement rather than estimated conversion probabilities. The internal queue is intended for manual follow-up review, not automated admissions decisions or exclusion from normal support.

## Machine learning methodology

### Prediction target

Whether an eligible prospect records an application start within 30 calendar days after their observation date.

### Candidate models

- Constant historical event-rate baseline
- Observed-intent rule baseline
- Ridge-regularized logistic regression
- Shallow decision tree

### Evaluation design

The initial experiment uses the first verified eligible snapshot per prospect, with nonoverlapping chronological training, validation and test populations. Outcome windows must mature before a subsequent split; features are restricted to pre-outcome observations.

Models are compared using precision, recall, PR AUC, ROC AUC, Brier score, calibration and lift within the highest-ranked 20% of prospects. Candidate selection is based on validation performance, with the test set reserved for evaluation. A preliminary performance gate must be met before a candidate artifact is saved.

To avoid fitting on an inadequately sized sample, training requires at least 50, 20 and 20 positive events and 100, 50 and 50 negative events in the training, validation and test sets, respectively. These are practical pilot guardrails, not a formal statistical power calculation.

No production scoring is implemented. Repeated daily scoring of existing prospects will require a separately validated longitudinal evaluation design.

## Reproducing the workflow

### Requirements

- Python 3.10 or later (no third-party Python packages required)
- R 4.2 or later for modeling
- R packages: `tidymodels`, `lubridate`, `glmnet`, `rpart`
- An authorized CRM export and access-controlled private storage

### 1. Configure data collection

Create a local, untracked `config.json` in the repository with paths appropriate to the deployment environment. For example:

```json
{
  "source_csv": "C:/path/to/authorized_export.csv",
  "private_data_dir": "C:/path/to/approved_private_data"
}
```

Create the private directory outside the repository. Generate a stable random secret once and store it as `hash_key.txt` in that directory (do not regenerate it between captures). For example, with Python from the private directory:

```powershell
py -c "import secrets; open('hash_key.txt', 'x', encoding='ascii').write(secrets.token_hex(32))"
```

The exclusive write prevents accidental replacement of an existing key.

### 2. Capture a daily snapshot

Run after the scheduled export has completed and synchronized. The initial implementation assumes the computer is configured to Eastern time.

```powershell
py capture_snapshot.py
```

The script creates two dated files in private storage:

- `snapshots/snapshot_YYYY-MM-DD.csv` — pseudonymized longitudinal observations
- `results/INTERNAL_queue_YYYY-MM-DD.csv` — internal outreach review queue containing CRM identifiers

Repeated same-day runs do not overwrite existing files. Checks reject stale modification dates, malformed records, duplicate identifiers, future event dates and substantial loss of previously tracked records. File freshness is a heuristic; export logs and expected record counts should also be reviewed. Data are never backdated to simulate historical observations.

For automation, configure Windows Task Scheduler to run the capture script after the scheduled export and file synchronization complete. Set the project directory as the working directory and prevent overlapping runs. No scheduled task is installed by the scripts.

### 3. Run tests

The repository includes tests based on synthetic records rather than institutional data.

```powershell
py -m unittest -v test_capture.py
```

### 4. Train and evaluate

In R, install the required packages:

```r
install.packages(c("tidymodels", "lubridate", "glmnet", "rpart"))
```

Once sufficient prospective outcomes have matured, select validation and test boundaries in advance:

```powershell
Rscript train_model.R "C:/path/to/approved_private_data" YYYY-MM-DD YYYY-MM-DD
```

Replace the first date with the validation start and the second with the test start. The script produces aggregate evaluation and calibration outputs and stops when the minimum sample requirements are not met.

## Responsible use and limitations

- **Temporal validity:** Current lifetime engagement counts cannot be used as if they were known before a historical conversion.
- **Measurement:** Email clicks can reflect automated activity, differences in email access and previous outreach intensity. Blank milestones do not necessarily indicate that an event never occurred.
- **Coverage:** Missing follow-up records and inconsistent milestones introduce uncertainty. Person-level application-start dates may not confirm a program-specific application.
- **Fairness:** Excluding protected attributes and geography does not establish that a model is fair. Engagement can reflect access and institutional contact patterns.
- **Interpretation:** Conversion propensity is not the causal effect of outreach. Any future intervention should be evaluated separately.
- **Human oversight:** Verify program, stage, contact permission and prior communications before outreach. Preserve standard access to admissions support regardless of rank.
- **Privacy:** Raw institutional exports, pseudonymous records, internal queues, configuration, secrets and fitted model artifacts must remain private. Public demonstrations should use synthetic data or institutionally approved aggregate results only.

The Python capture workflow has been tested with synthetic CSVs. The R training workflow is an experimental implementation that has not yet been executed or validated on a mature prospective dataset.

## Roadmap

- [x] Implement read-only daily snapshot collection
- [x] Add privacy safeguards, schema checks and synthetic tests
- [x] Implement rule-based engagement prioritization
- [x] Implement a chronological ML evaluation framework
- [ ] Accumulate mature prospective conversion outcomes
- [ ] Train and evaluate candidate classification models
- [ ] Test incremental value of rolling engagement features
- [ ] Evaluate score stability, calibration and equity on new cohorts
- [ ] Assess the impact of outreach through an appropriately designed pilot

The goal is to connect data engineering, behavioral analytics and responsible machine learning to a concrete enrollment-operations challenge, with reproducibility and temporal integrity at the center of the project.
