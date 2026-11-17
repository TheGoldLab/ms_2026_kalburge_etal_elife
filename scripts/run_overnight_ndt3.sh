#!/usr/bin/env bash
# Refit everything with the NDT {1, 2, 3} main model (2026-11-17), with cross-validation for the
# model comparisons, then rerun every simulation that reads the fits. Stops at the first failure.
#
# Run from the project root, detached (one or two nights; each step logs to data/processed/logs_ndt3/):
#
#     nohup caffeinate -i bash scripts/run_overnight_ndt3.sh > data/processed/run_overnight_ndt3.log 2>&1 &
#
# A step can be skipped on a rerun with START_AT=<step number>, e.g. START_AT=5 to begin with the
# change-point models. The current results are copied (not moved) to a backup folder first.
set -euo pipefail

PROCESSED=data/processed
LOGS=$PROCESSED/logs_ndt3
mkdir -p "$LOGS"
START_AT=${START_AT:-0}

log() { echo "$(date '+%Y-%m-%d %H:%M:%S')  $*"; }
run() {  # run <step> <log name> <command...>
    local step=$1 name=$2
    shift 2
    if (( step < START_AT )); then
        log "skip step $step: $name"
        return
    fi
    log "step $step: $name: $*"
    "$@" > "$LOGS/$name.log" 2>&1
    log "step $step: $name done"
}

STOPPING_ALTERNATIVES="ndt12 flat flat_guess_tc knots fixed_cv per_block_tc tc_by_snr shared_rates"
CV_MODELS="main ndt12 flat flat_guess_tc knots knee_flat fixed_cv per_block_tc tc_by_snr no_noise shared_rates"

if (( START_AT == 0 )); then
    BACKUP=$PROCESSED/backup_$(date +%Y-%m-%d)_before_ndt3
    mkdir -p "$BACKUP"
    cp -p "$PROCESSED"/*.pkl "$BACKUP"/
    log "copied current results to $BACKUP"
fi

# 1-2: main and the nested variants the patch needs, then the nested-start patch of main.
run 1 fits_main_nested uv run python scripts/run_stopping_fits.py main knee_flat no_noise
run 2 patch_main uv run python scripts/patch_main_from_nested.py
run 2 guess_share_main uv run python scripts/add_guess_share.py

# 3: the other alternatives (some warm-start from main), the per-SNR MX fit, and the prior check.
# shellcheck disable=SC2086
run 3 fits_alternatives uv run python scripts/run_stopping_fits.py $STOPPING_ALTERNATIVES mx_by_snr no_penalty
run 3 guess_share_all uv run python scripts/add_guess_share.py

# 4: cross-validation of main and every alternative in Figure03S01.
# shellcheck disable=SC2086
run 4 cv_stopping uv run python scripts/run_stopping_fits.py --cv-only $CV_MODELS

# 5: change-point model set, refit and cross-validated.
run 5 cp_models_rc uv run python scripts/run_stopping_fits_cp_models.py --task RC --refit --cv
run 5 cp_models_mxsc uv run python scripts/run_stopping_fits_cp_models.py --task MXSC --refit --cv

# 6: simulations that read the fits.
run 6 bootstrap uv run python scripts/run_stopping_bootstrap.py
run 6 late_slope uv run python scripts/run_stopping_late_slope.py
run 6 optimal_collapse uv run python scripts/run_optimal_collapse.py 16
run 6 rc_ideal_observer uv run python scripts/run_rc_ideal_observer.py 16
run 6 cp_ideal_observer uv run python scripts/run_cp_ideal_observer.py 16
run 6 cp_incentives_rc uv run python scripts/run_cp_model_incentives.py --task RC
run 6 cp_incentives_mxsc uv run python scripts/run_cp_model_incentives.py --task MXSC
run 6 step_null_rc uv run python scripts/run_cp_step_null.py --task RC
run 6 step_null_mxsc uv run python scripts/run_cp_step_null.py --task MXSC
run 6 reweighting_mxsc uv run python scripts/run_cp_reweighting_test.py --task MXSC
run 6 reweighting_rc uv run python scripts/run_cp_reweighting_test.py --task RC
run 6 reward_incentives uv run python scripts/run_reward_incentives.py

# 7: model checks for the Methods (slowest; last so the figures' inputs are ready first).
run 7 cp_recovery_rc uv run python scripts/run_cp_model_recovery.py --task RC
run 7 cp_recovery_mxsc uv run python scripts/run_cp_model_recovery.py --task MXSC
run 7 cp_profiles_rc uv run python scripts/run_cp_profiles.py --task RC
run 7 cp_profiles_mxsc uv run python scripts/run_cp_profiles.py --task MXSC

log "all steps done"
