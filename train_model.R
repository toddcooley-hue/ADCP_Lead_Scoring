# ADCP 30-day application-start pilot. Reads pseudonymized Python snapshots.
# Run only when enough outcomes mature. R and packages required.
suppressPackageStartupMessages({ library(tidymodels); library(lubridate) })
set.seed(42)
args <- commandArgs(trailingOnly=TRUE)
if(length(args)!=3) stop("Usage: Rscript train_model.R private_data_dir validation_start test_start")
args <- c("train",args); mode <- args[1]
archive <- file.path(args[2],"snapshots")
results <- file.path(args[2],"results")
dir.create(results,recursive=TRUE,showWarnings=FALSE)
features <- c("log_inquiry_age","inquiry_missing","log_click_age",
              "click_missing","log_clicks","click_count_missing")
horizon <- 30L; top_fraction <- .20
no_na <- function(x) replace_na(x,FALSE)
read_snap <- function(path) {
  x <- read_csv(path,col_types=cols(key=col_character(),as_of=col_date(),
    eligible=col_logical(),eligibility_verified=col_logical(),start=col_date(),
    bad_label=col_logical(),.default=col_double()),show_col_types=FALSE)
  stopifnot(all(c("key","as_of","eligible","eligibility_verified","start","bad_label","rule",features) %in% names(x)),
    !anyNA(x$key),!anyDuplicated(x$key),n_distinct(x$as_of)==1,nrow(problems(x))==0,
    !anyNA(x[,c("eligible","eligibility_verified","bad_label","rule",features)]))
  x
}
if(mode!="train"||length(args)!=4) stop("Usage: train data_dir validation_start test_start")
v_start <- as.Date(args[3]); t_start <- as.Date(args[4])
stopifnot(!is.na(v_start),!is.na(t_start),v_start<t_start)
paths <- sort(list.files(archive,pattern="^snapshot_[0-9]{4}-[0-9]{2}-[0-9]{2}\\.csv$",full.names=TRUE))
if(length(paths)<3) stop("Insufficient snapshots; keep collecting dated exports.")
snapshots <- map(paths,read_snap)
for(i in seq.int(2,length(snapshots))) {
  a <- snapshots[[i-1]]$key; b <- snapshots[[i]]$key
  if (length(intersect(a,b))/min(length(a),length(b)) < .80)
    stop("Low snapshot ID continuity; check hash secret and full-export coverage.")
}
all <- bind_rows(snapshots)
stopifnot(!anyDuplicated(all[c("key","as_of")]))
latest <- max(all$as_of)
# For each snapshot, use the earliest archived full-population export at least
# 30 days later to observe labels. Missing IDs/milestone inconsistencies = unknown.
dates <- sort(unique(all$as_of))
follow <- function(d) { valid <- dates[dates>=d+horizon]; if(length(valid)) min(valid) else as.Date(NA) }
# One first eligible snapshot per person; disjoint people across time splits.
# This validates generalization to newly observed prospects, not repeated daily scoring.
anchors <- all |> filter(eligible,eligibility_verified) |> arrange(as_of) |> group_by(key) |> slice_head(n=1) |> ungroup()
anchors$observed_on <- as.Date(vapply(as.numeric(anchors$as_of),function(d) as.numeric(follow(as.Date(d,origin="1970-01-01"))),numeric(1)),origin="1970-01-01")
labels <- all |> select(key,observed_on=as_of,outcome_date=start,bad_outcome=bad_label)
dat <- left_join(anchors,labels,by=c("key","observed_on"),relationship="many-to-one") |>
  mutate(known=!is.na(observed_on)&!is.na(bad_outcome)&!bad_outcome&
      (is.na(outcome_date)|outcome_date>as_of),
    y=factor(if_else(no_na(outcome_date>as_of & outcome_date<=as_of+horizon),"yes","no"),levels=c("yes","no")),
    split=case_when(as_of<v_start & observed_on<v_start~"train",
      as_of>=v_start & as_of<t_start & observed_on<t_start~"validation",
      as_of>=t_start & observed_on<=latest~"test",TRUE~"excluded"))
# Require the outcome observation export itself to precede the next split.
audit <- dat |> count(split,known,name="records")
write_csv(audit,file.path(results,"label_maturity_audit.csv"))
dat <- dat |> filter(known,split!="excluded")
splits <- split(dat,dat$split)
required_splits <- c("train","validation","test")
if(!all(required_splits %in% names(splits))) stop("Need three mature chronological splits.")
sizes <- map_dfr(required_splits,function(s) tibble(split=s,n=nrow(splits[[s]]),
  events=sum(splits[[s]]$y=="yes"),non_events=sum(splits[[s]]$y=="no")))
write_csv(sizes,file.path(results,"sample_sizes.csv"))
# Conservative pilot minimums, not a formal power calculation.
if(any(sizes$events<c(50,20,20))||any(sizes$non_events<c(100,50,50)))
  stop("Too few mature outcomes for pilot validation; see sample_sizes.csv.")
training <- splits$train |> select(y,all_of(features))
formula <- reformulate(features,response="y")
rec <- recipe(formula,data=training) |> step_zv(all_predictors()) |> step_normalize(all_numeric_predictors())
ridge <- logistic_reg(penalty=.05,mixture=0) |> set_engine("glmnet",standardize=FALSE) |> set_mode("classification")
tree <- decision_tree(cost_complexity=.01,tree_depth=3,min_n=30) |> set_engine("rpart",minbucket=15) |> set_mode("classification")
fits <- list(ridge=workflow() |> add_recipe(rec) |> add_model(ridge) |> fit(data=training),
             tree=workflow() |> add_formula(formula) |> add_model(tree) |> fit(data=training))
base <- mean(training$y=="yes")
# Rule comparison ranks same fixed fraction; ties resolved by anonymous key.
# Constant baseline uses expected random-selection precision/lift, not arbitrary ties.
eval <- function(d,p,name,s,baseline=FALSE,rule=FALSE) {
  y <- as.integer(d$y=="yes"); k <- ceiling(top_fraction*nrow(d))
  ix <- if(rule) order(-p,d$click_missing,d$log_click_age,d$inquiry_missing,d$log_inquiry_age,d$key)[seq_len(k)] else order(-p,d$key)[seq_len(k)]
  precision <- if(baseline) mean(y) else mean(y[ix])
  recall <- if(baseline) k/nrow(d) else sum(y[ix])/sum(y)
  tibble(split=s,model=name,n=length(y),events=sum(y),observed=mean(y),
    mean_prediction=if(rule) NA_real_ else mean(p),
    brier=if(rule) NA_real_ else mean((p-y)^2),
    roc_auc=roc_auc_vec(d$y,p,event_level="first"),
    pr_auc=pr_auc_vec(d$y,p,event_level="first"),
    selected=k,precision_top20=precision,recall_top20=recall,lift_top20=precision/mean(y))
}
prob <- function(f,d) predict(f,new_data=d[,features],type="prob")$.pred_yes
metrics_for <- function(s) {
  d <- splits[[s]]
  bind_rows(eval(d,rep(base,nrow(d)),"constant",s,baseline=TRUE),
    eval(d,d$rule,"intent_rule",s,rule=TRUE),
    map_dfr(names(fits),function(n) eval(d,prob(fits[[n]],d),n,s)))
}
validation <- metrics_for("validation")
# Choose by held-out validation lift, then Brier; never use test for selection.
chosen <- validation |> filter(model %in% names(fits)) |> arrange(desc(lift_top20),brier,model) |> slice_head(n=1) |> pull(model)
test <- metrics_for("test")
metrics <- bind_rows(validation,test)
write_csv(metrics,file.path(results,"metrics.csv"))
calibration <- map_dfr(c("validation","test"),function(s) {
  d <- splits[[s]]
  map_dfr(names(fits),function(n) {
    tibble(p=prob(fits[[n]],d),y=as.integer(d$y=="yes")) |>
      mutate(bin=cut(p,breaks=seq(0,1,.1),include.lowest=TRUE)) |>
      group_by(bin) |> summarize(n=n(),predicted=mean(p),observed=mean(y),.groups="drop") |>
      mutate(split=s,model=n,.before=1)
  })
})
write_csv(calibration,file.path(results,"calibration.csv"))
m <- filter(test,model==chosen); b <- filter(test,model=="constant"); r <- filter(test,model=="intent_rule")
# Preliminary operational gate, not proof of benefits/fairness or formal deployment approval.
gate <- isTRUE(m$lift_top20>1.2 & m$precision_top20>r$precision_top20 &
  m$brier<b$brier & abs(m$mean_prediction-m$observed)<.05)
receipt <- tibble(chosen=chosen,pilot_gate=gate,validation_start=v_start,test_start=t_start,
  test_observed_through=max(splits$test$observed_on),horizon_days=horizon)
write_csv(receipt,file.path(results,"pilot_gate.csv"))
# Save only fitted workflow and metadata; training IDs not included.
# Local confidential artifact; do not publish institutional trained objects without approval.
if(gate) {
  saveRDS(list(fit=fits[[chosen]],features=features,horizon=horizon,pilot_gate=gate,
    test_observed_through=max(splits$test$observed_on)),file.path(results,paste0("pilot_candidate_",latest,".rds")))
}
writeLines(capture.output(sessionInfo()),file.path(results,"session_info.txt"))
message("Candidate: ",chosen,"; pilot gate: ",gate,". Review metrics and calibration before human-reviewed pilot.")
