#!/usr/bin/env bash
# Rerun the cross-validation made before the held-out likelihood floor (pigeon.stopping.CV_LIK_FLOOR,
# 2026-11-18): the stopping-model CV (Figure02S01) and the RC change-point model CV. The fits are
# loaded, not refit. The new CV tables keep each held-out trial's likelihood (``heldout_lik``), so
# other floors can be checked later without refitting. The MXSC change-point CV ran with the floor
# already (run_overnight_ndt3.sh step 5 started after the change), so it is not rerun here.
#
# Waits for run_overnight_ndt3.sh to finish first (both use every core). Run from the project root:
#
#     nohup caffeinate -i bash scripts/run_cv_floor.sh > data/processed/run_cv_floor.log 2>&1 &
set -euo pipefail

PROCESSED=data/processed
LOGS=$PROCESSED/logs_ndt3
CV_MODELS="main ndt12 flat flat_guess_tc knots knee_flat fixed_cv per_block_tc tc_by_snr no_noise shared_rates"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S')  $*"; }

while pgrep -f run_overnight_ndt3.sh > /dev/null; do
    sleep 300
done
log "run_overnight_ndt3.sh finished"

BACKUP=$PROCESSED/backup_$(date +%Y-%m-%d)_cv_before_floor
mkdir -p "$BACKUP"
cp -p "$PROCESSED"/stopping_cv_*.pkl "$BACKUP"/
log "copied the CV tables to $BACKUP"

log "cv_stopping_floor: start"
# shellcheck disable=SC2086
uv run python scripts/run_stopping_fits.py --cv-only $CV_MODELS > "$LOGS/cv_stopping_floor.log" 2>&1
log "cv_stopping_floor: done"

log "cp_models_rc_cv_floor: start"
uv run python scripts/run_stopping_fits_cp_models.py --task RC --redo-cv > "$LOGS/cp_models_rc_cv_floor.log" 2>&1
log "cp_models_rc_cv_floor: done"
log "all done"
