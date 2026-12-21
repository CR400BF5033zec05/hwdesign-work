#!/usr/bin/env bash
# Run only in the extracted revision2_run directory on the NYU Linux VM.
set -euo pipefail
cd "$(dirname "$0")"
if [[ -e results ]]; then
    echo "results already exists; rename it before rerunning to preserve prior evidence." >&2
    exit 1
fi
VITIS=/eda/xilinx/2026.1/Vitis/bin/vitis-run
[[ -x "$VITIS" ]] || { echo "Cannot locate $VITIS" >&2; exit 1; }
mkdir -p results/transactions
{ python test_model.py; python test_revision2.py; } | tee results/python_tests.log
"$VITIS" --mode hls --tcl run_csim.tcl 2>&1 | tee results/csim.log
"$VITIS" --mode hls --tcl run_full.tcl 2>&1 | tee results/full_build.log
p=pa_controller_prj/solution1
cp "$p/syn/report/pa_controller_csynth.rpt" results/
cp "$p/syn/report/pa_controller_Pipeline_VITIS_LOOP_382_2_csynth.rpt" results/
cp "$p/sim/report/pa_controller_cosim.rpt" results/
cp "$p/sim/report/verilog/lat.rpt" results/
cp "$p"/sim/tv/cdatafile/c.pa_controller.autotvin_in_stream_*.dat results/transactions/
cp "$p"/sim/tv/cdatafile/c.pa_controller.autotvout_*.dat results/transactions/
cp "$p"/sim/tv/rtldatafile/rtl.pa_controller.autotvout_*.dat results/transactions/
python compare_transactions.py | tee results/transaction_comparison.log
# Exclude the generated Vitis project and any caches. Keep actual source and evidence.
python - <<'PY'
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
with ZipFile("revision2_evidence.zip","w",ZIP_DEFLATED) as z:
    for f in sorted(Path("results").rglob("*")):
        if f.is_file(): z.write(f,f)
    for name in ("prompt.md","pa_controller.cpp","pa_controller.hpp","testbench.cpp",
                 "golden_model.py","test_model.py","test_revision2.py",
                 "compare_transactions.py","run_full.tcl","run_csim.tcl","run_revision2.sh"):
        z.write(name,name)
print("Created revision2_evidence.zip — upload this to the chat for report update.")
PY
