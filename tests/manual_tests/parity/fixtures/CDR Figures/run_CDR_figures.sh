#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
STATISTICS_ARGS=()
STATISTICS_MODE=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --higher-statistics)
            [[ -z "$STATISTICS_MODE" ]] || { echo "Choose only one statistics option" >&2; exit 2; }
            STATISTICS_MODE=higher
            STATISTICS_ARGS+=(--higher-statistics)
            shift ;;
        --rounds-factor|--target-rounds)
            option="$1"
            [[ $# -ge 2 && "$2" =~ ^[1-9][0-9]*$ ]] || { echo "$option requires a positive integer" >&2; exit 2; }
            [[ -z "$STATISTICS_MODE" ]] || { echo "Choose only one statistics option" >&2; exit 2; }
            STATISTICS_MODE="$option"
            STATISTICS_ARGS+=("$option" "$2")
            shift 2 ;;
        --help|-h)
            echo "Usage: $0 [--higher-statistics | --rounds-factor N | --target-rounds N]"
            echo "Default runs force a full rerun. Statistics modes continue compatible RayPyNG 2.0.0a5 sweeps."
            exit 0 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done
RUNNERS=(
    "beamlines/si1-harmony-x/simulations/characterization/run_CDR_figures.sh"
    "beamlines/si2-delixirs/simulations/characterization/run_CDR_figures.sh"
    "beamlines/si3-qmap/simulations/characterization/run_CDR_figures.sh"
    "beamlines/si4-hr-rixs/beamline/simulations/characterization/run_CDR_figures.sh"
    "beamlines/si5-csi/simulations/characterization/run_CDR_figures.sh"
    "beamlines/si6-ai-xpress/simulations/characterization/run_CDR_figures.sh"
    "beamlines/si7-10cubed/simulations/characterization/run_CDR_figures.sh"
    "beamlines/si8-matname/simulations/characterization/run_CDR_figures.sh"
)

for runner in "${RUNNERS[@]}"; do
    echo "==> Running CDR simulation set: $runner"
    if [[ ${#STATISTICS_ARGS[@]} -gt 0 ]]; then
        "$REPO_ROOT/$runner" "${STATISTICS_ARGS[@]}"
    else
        "$REPO_ROOT/$runner"
    fi
done

echo "All selected CDR simulations completed. Regenerate the figures with:"
echo "  \"$REPO_ROOT/.venv/bin/python\" \"$SCRIPT_DIR/generate_cdr_figures.py\" --final"
