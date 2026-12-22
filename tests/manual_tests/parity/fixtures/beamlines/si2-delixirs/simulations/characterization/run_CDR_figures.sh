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
cd "$SCRIPT_DIR"

for script in simulation_1200.py simulation_2400.py simulation_1200_rp.py simulation_2400_rp.py; do
    echo "==> Running CDR high-flux simulation: $script"
    "$PYTHON_BIN" "$script"
done

XPCS_DIR="$(cd "$SCRIPT_DIR/../xpcs_branch" && pwd)"
for script in simulation_vls1_coherent.py simulation_vls2_coherent.py; do
    echo "==> Running CDR XPCS simulation: $script"
    (cd "$XPCS_DIR" && "$PYTHON_BIN" "$script")
done

LOW_ENERGY_DIR="$(cd "$SCRIPT_DIR/../cdr_1200_low_energy_extension" && pwd)"
for script in simulation_1200.py simulation_1200_rp.py; do
    echo "==> Running CDR low-energy extension simulation: $script"
    (cd "$LOW_ENERGY_DIR" && "$PYTHON_BIN" "$script")
done
echo "==> Stitching CDR low-energy extension exports"
(cd "$LOW_ENERGY_DIR" && "$PYTHON_BIN" eval_stitch.py)
