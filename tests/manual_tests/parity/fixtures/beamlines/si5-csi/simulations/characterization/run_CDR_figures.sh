#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROUNDS_FACTOR=1
TARGET_ROUNDS=""
STATISTICS_MODE=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --higher-statistics)
            [[ -z "$STATISTICS_MODE" ]] || { echo "Choose only one statistics option" >&2; exit 2; }
            STATISTICS_MODE=higher; ROUNDS_FACTOR=5; shift ;;
        --rounds-factor|--target-rounds)
            option="$1"
            [[ $# -ge 2 && "$2" =~ ^[1-9][0-9]*$ ]] || { echo "$option requires a positive integer" >&2; exit 2; }
            [[ -z "$STATISTICS_MODE" ]] || { echo "Choose only one statistics option" >&2; exit 2; }
            STATISTICS_MODE="$option"
            if [[ "$option" == --rounds-factor ]]; then ROUNDS_FACTOR="$2"; else TARGET_ROUNDS="$2"; fi
            shift 2 ;;
        --help|-h)
            echo "Usage: $0 [--higher-statistics | --rounds-factor N | --target-rounds N]"; exit 0 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done
export B3_CDR_ROUNDS_FACTOR="$ROUNDS_FACTOR"
export B3_CDR_FORCE=true
unset B3_CDR_TARGET_ROUNDS
if [[ -n "$STATISTICS_MODE" ]]; then export B3_CDR_FORCE=false; fi
if [[ -n "$TARGET_ROUNDS" ]]; then export B3_CDR_TARGET_ROUNDS="$TARGET_ROUNDS"; fi
REPO_ROOT="$(cd "$SCRIPT_DIR/../../../.." && pwd)"
PYTHON_BIN="${PYTHON:-$REPO_ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON_BIN" ]]; then
    echo "Python interpreter not executable: $PYTHON_BIN" >&2
    exit 1
fi
RAYPYNG_VERSION="$("$PYTHON_BIN" -c 'import importlib.metadata as m; print(m.version("raypyng"))')"
if [[ "$RAYPYNG_VERSION" != "2.0.0a6" ]]; then
    echo "These continuation runners require RayPyNG 2.0.0a6; found $RAYPYNG_VERSION" >&2
    exit 1
fi

# The validated refocused scans are the active SI5 CDR inputs when their
# readiness marker is present; otherwise rerun the standard characterization.
REFOCUS_DIR="$(cd "$SCRIPT_DIR/../cdr_vls_refocus" && pwd)"
if [[ -f "$REFOCUS_DIR/validated_performance.json" ]]; then
    echo "==> Running validated refocused CSI CDR performance scans"
    (cd "$REFOCUS_DIR" && "$PYTHON_BIN" simulation_performance.py --phase both)
    (cd "$REFOCUS_DIR" && "$PYTHON_BIN" eval_performance.py)
else
    cd "$SCRIPT_DIR"
    for script in simulation_horizontal.py simulation_vertical.py simulation_horizontal_rp.py simulation_vertical_rp.py; do
        echo "==> Running CDR simulation: $script"
        "$PYTHON_BIN" "$script"
    done
fi
