# Adaptive QAM PA Power-Backoff Controller — Verification Results

**Unit 5 command-response mini-project (take-home)**  
**Verification date:** December 20, 2026 (revision 2, completed)  
**Top-level kernel:** `pa_controller`  
**Toolchain:** AMD Vitis HLS 2026.1, Vivado xsim  
**Target:** xc7z020clg400-1 (Zynq-7020), 10 ns clock (100 MHz)

## Interface

The kernel uses two 128-bit AXI4-Stream interfaces. CONFIG, PROCESS and END travel in-band on the input stream. AXI4-Lite carries host activation/control and status only. The synthesized interface uses ap_ctrl_hs, active-low synchronous reset, 32-bit AXI-Lite data and 128-bit stream TDATA, with TVALID, TREADY, TLAST, TKEEP and TSTRB.

All field ranges below are inclusive, with bit 0 the least significant bit. Reserved input bits are unused by the implementation and should be set to zero.

### CONFIG (0x01) — one header beat

| Bits | Field | Representation |
|---|---|---|
| 7:0 | command | uint8, 0x01 |
| 23:8 | initial_power_code | signed 16-bit, 0.1 dBm |
| 39:24 | minimum_power_code | signed 16-bit, 0.1 dBm |
| 55:40 | power_step | unsigned 16-bit, 0.1 dB |
| 88:56 | error_threshold | unsigned Q5.28, 33 bits |
| 104:89 | clipping_threshold | positive signed Q1.14, 16 bits |
| 115:105 | max_clip_count | unsigned 11-bit count, 0–1024 |
| 127:116 | reserved | unused |

A valid CONFIG replaces all prior configuration and resets current power to the supplied initial value. It produces no PROCESS response.

### PROCESS (0x02) — one header, then nsamp sample beats

| Bits | Header field | Representation |
|---|---|---|
| 7:0 | command | uint8, 0x02 |
| 23:8 | tx_id | unsigned 16-bit transaction identifier |
| 39:24 | nsamp | unsigned 16-bit count; legal range 1–1024 |
| 127:40 | reserved | unused |

The header is a standalone command beat; its TLAST value is ignored, as are CONFIG and END header TLAST values. The following burst contains exactly nsamp sample beats, with TLAST asserted on the final sample only.

| Bits | Sample field | Representation |
|---|---|---|
| 15:0 | I_ref | signed Q1.14 |
| 31:16 | Q_ref | signed Q1.14 |
| 47:32 | I_meas | signed Q1.14 |
| 63:48 | Q_meas | signed Q1.14 |
| 127:64 | reserved | unused |

One complex sample comparison uses four 16-bit components, so it carries 64 useful data bits in each 128-bit stream beat.

### END (0x03) — one header beat

| Bits | Field |
|---|---|
| 7:0 | command = 0x03 |
| 127:8 | unused |

END terminates the current activation normally without producing a PROCESS response.

### PROCESS response (0x82) — one output beat

| Bits | Field | Representation |
|---|---|---|
| 7:0 | response code | uint8, 0x82 |
| 23:8 | tx_id | echoed uint16 |
| 56:24 | mean_error | unsigned Q5.28, 33 bits |
| 67:57 | clip_count | unsigned 11-bit count |
| 68 | decision | 0 = PASS, 1 = FAIL |
| 84:69 | current_power_code | signed 16-bit, 0.1 dBm |
| 127:85 | reserved | zero |

The response is a single AXI beat with TLAST = 1 and TKEEP/TSTRB all ones. No response is produced for an incomplete or fatal PROCESS transaction.

### Status and error codes

| Error code | Meaning |
|---:|---|
| 0 | No error |
| 1 | PROCESS before CONFIG |
| 2 | Zero-length PROCESS |
| 3 | Early sample TLAST |
| 4 | Missing final sample TLAST |
| 5 | Unknown command |
| 6 | Zero power step |
| 7 | CONFIG minimum power exceeds initial power |
| 8 | Non-positive clipping threshold |
| 9 | Sample count out of range; also CONFIG max_clip_count > 1024 |

Status outputs are halted (1 bit), error (8 bits), and offending_tx_id (16 bits). Fatal errors set status and return without draining further stream input. When multiple validation errors are present, the first error in the specified validation order is reported. A fatal PROCESS does not produce a response for that failed transaction; previously completed responses remain valid. CONFIG errors use transaction ID zero, PROCESS errors use the header's ID, and unknown commands use bits 23:8 for diagnostic purposes.

Configuration and requested power persist across PROCESS commands within one activation only. The error accumulator and clip count reset for each window. Configuration and status reset on a fresh activation. Recovery is the host's responsibility using fresh streams and a fresh activation.

## Design

The accelerator processes windows of reference and measured QAM constellation samples. It estimates mean squared constellation error and counts clipped complex samples. If either configured quality limit is exceeded, it reduces the requested transmitter power by one configurable step, bounded by a minimum power. Otherwise, the power remains unchanged. The host provides further observation windows and terminates the activation with END.

The intended application is a digital feedback controller for a PA operating near compression. Higher-order QAM requires amplitude and phase fidelity; measured constellation displacement provides a useful distortion indicator. The output is a requested power in physical units, not a raw PMIC register value. An external transmitter controller must translate that request into hardware-specific settings.

The error metric is deliberately simplified. It is not normalized RMS EVM, EVM in dB, BER, or SNR. The accelerator does not model the analog PA, measure RF power directly, or automatically increase power.

### Numeric formats and arithmetic

The signed Q1.14 I/Q representation has one sign bit, one integer bit and 14 fractional bits. Its range is −2 to 1.99993896484375; the scale is 2^-14. These values are normalized baseband amplitudes, not volts, watts or dBm. Reference and measured samples must use the same normalization.

A signed power code is converted to dBm by dividing by 10. Examples: 250 = +25.0 dBm, 235 = +23.5 dBm, 0 = 0 dBm and −50 = −5.0 dBm. A power step of 5 represents a 0.5 dB decrement.

For each sample, compute eI = I_meas − I_ref, eQ = Q_meas − Q_ref, and error_sample = eI² + eQ². Accumulate across the window and calculate mean_error = error_sum/nsamp. Compare raw fixed-point integers with matching scales.

| Quantity | C++ width / type | Fraction bits or units |
|---|---|---|
| I/Q and clipping threshold | ap_int<16> | 14 |
| eI, eQ | ap_int<17> | 14 |
| Individual squares | ap_int<34> | 28 |
| Sample error | ap_uint<33> | 28 |
| Window error accumulator | ap_uint<43> | 28 |
| Division quotient | ap_uint<43> | 28 |
| Division remainder | ap_uint<16> | raw integer remainder |
| Mean error and threshold | ap_uint<33> | 28 |
| Component absolute magnitude | ap_uint<17> | 14 |
| Clip count | ap_uint<11> | count |
| Intermediate backoff candidate | ap_int<18> | 0.1 dBm |
| Requested power and minimum | ap_int<16> | 0.1 dBm |

The 43-bit accumulator provides ten extra bits for 1024 samples. The maximum difference of two signed 16-bit samples is 65535 raw units; the sum of two squared differences fits in 33 unsigned bits. The mean error uses round-to-nearest, ties away from zero: for nonnegative quotient q and remainder r, increment q if 2r >= nsamp. Saturate the externally visible mean at (2^33 − 1) rather than wrap.

A sample is clipped if either absolute measured component is at least the clipping threshold. A complex sample contributes at most one count. A window fails only if mean_error > error_threshold or clip_count > max_clip_count; equality passes. On failure, current_power_code = max(minimum_power_code, current_power_code − power_step). On success, leave power unchanged.

## Targets

### Results table

| Criterion | Target | Observed result | Status | Evidence |
|---|---|---|---|---|
| Python functional verification | All tests pass | 39/39 (20 original + 19 additional) | PASS | results/python_tests.log |
| C simulation | No failed checks | 47/47, 0 failed | PASS | results/csim.log |
| RTL co-simulation | No failed checks | 47/47, 0 failed; Verilog Pass | PASS | results/full_build.log; results/pa_controller_cosim.rpt |
| FPGA part | xc7z020clg400-1 | xc7z020-clg400-1 | PASS | results/pa_controller_Pipeline_VITIS_LOOP_382_2_csynth.rpt |
| Clock target | 10 ns (100 MHz) | Estimated 6.836 ns; estimated Fmax 146.28 MHz | PASS (HLS estimate) | results/pa_controller_csynth.rpt; results/full_build.log |
| Sample-loop initiation interval | II=1 in revision 2 | Achieved II=1, iteration latency 4 cycles | PASS | results/pa_controller_Pipeline_VITIS_LOOP_382_2_csynth.rpt |
| 128-bit stream | 128 bits in and out | Both TDATA ports 128 bits | PASS | results/pa_controller_csynth.rpt |
| Maximum window | 1024 samples | Maximum legal window test passed | PASS | results/full_build.log |
| FPGA resource capacity | Fit target device | 2155 LUT, 1856 FF, 2 DSP, 0 BRAM18 | PASS (HLS estimate) | results/pa_controller_csynth.rpt |
| End-to-end throughput | Measure co-simulation interval | Average 92 cycles/activation; 1.087 M activations/s at 100 MHz | Recorded; no numeric end-to-end target specified | results/pa_controller_cosim.rpt |

### Co-simulation timing (10 ns simulation clock)

The top-level kernel handles variable-length command sequences; its static HLS latency is unknown because the outer loop terminates on END or error. Report the measured co-simulation timing rather than interpreting the static question marks as a failure.

| Metric | Min (cycles) | Average (cycles) | Max (cycles) |
|---|---:|---:|---:|
| Top-level activation latency | 4 | 78 | 1088 |
| Top-level activation interval | 18 | 92 | 1102 |

At 100 MHz, latency is 0.04 µs minimum, 0.78 µs average and 10.88 µs maximum. The interval is 0.18 µs minimum, 0.92 µs average and 11.02 µs maximum. The report gives total execution time of 4411 cycles (44.11 µs), and results/transaction_comparison.log records 48 activations. There are 47 named C++ checks; the number of activations need not equal the number of checks.

The reciprocal of the measured average activation interval is 100 MHz / 92 = approximately 1,086,957 activations/s for this mixed test suite. This is **not** complex-sample throughput: activations may contain different numbers of PROCESS windows, and the suite includes error exits. The sample loop's achieved II=1 supports a theoretical steady-state rate of 100 million complex sample comparisons/s at the target clock with no stream stalls. End-to-end samples/s for a fixed workload was not separately measured. Co-simulation results are simulation-cycle measurements, not laboratory RF measurement.

### HLS resource estimates

| Resource | Used | Available | Utilization |
|---|---:|---:|---:|
| LUT | 2155 | 53200 | 4.05% |
| FF | 1856 | 106400 | 1.74% |
| DSP | 2 | 220 | 0.91% |
| BRAM18 | 0 | 280 | 0% |

The pipelined sample-processing submodule accounts for 408 LUTs, 310 FFs and both DSPs. The unsigned division and remainder units each account for 317 LUTs and 526 FFs; they are notable overhead outside the streaming sample loop. Estimated clock uncertainty is 2.70 ns. Resource counts and Fmax are HLS synthesis estimates, not post-place-and-route measurements.

## Verification

The revision-2 VM run executed test_model.py (20 named tests) and test_revision2.py (19 additional checks), all passing. The VM logs show successful C simulation and Verilog RTL co-simulation using the expanded testbench.cpp, with 47 checks and zero failures in each. Evidence: results/python_tests.log, results/csim.log and results/full_build.log. The table distinguishes test coverage from the accelerator's own quality-decision PASS/FAIL.

| Case | Expected behavior | Python | C sim | RTL co-sim |
|---|---|---|---|---|
| A | Perfect constellation keeps power unchanged | PASS | PASS | PASS |
| B | Small acceptable hand-computed error | PASS | PASS | PASS |
| C | Excessive error triggers backoff | PASS | PASS | PASS |
| D | Clipping counted once per complex sample | PASS | PASS | PASS |
| E | Repeated backoff, then stable power on acceptable window | PASS | PASS | PASS |
| F | Minimum-power saturation | PASS | PASS | PASS |
| G | CONFIG replacement resets state and power | PASS | PASS | PASS |
| H | Equality at configured limits is acceptable | PASS | PASS | PASS |
| I | Signed negative power-code handling | PASS | PASS | PASS |
| Rounding below half | 1/3 raw units rounds to 0 | PASS | PASS | PASS |
| Rounding tie | 1/2 raw units rounds to 1 | PASS | PASS | PASS |
| Rounding above half | 2/3 raw units rounds to 1 | PASS | PASS | PASS |
| Window limit | Maximum legal observation window, 1024 samples | PASS | PASS | PASS |

### Independent hand-computed reference — Case B

For the first complex sample, the reference I/Q is (0.25, 0.25) and the measured I/Q is (0.3125, 0.1875). Thus eI = +1/16 and eQ = −1/16, giving squared error (1/16)² + (−1/16)² = 1/128 = 0.0078125. All four samples in Case B have the same squared error, so the mean is also 1/128. In Q5.28, the expected integer is 2²⁸ / 128 = **2,097,152**. The configured 0.01 threshold is 2,684,355 raw units, and all measured magnitudes are below the clipping threshold 1.5. Therefore the expected output is mean error 2,097,152, clip count 0, PASS, and unchanged power code 250 (25.0 dBm).

Independent arithmetic and test inputs: test_model.py, function test_b_small_acceptable_error_hand_checked(); testbench.cpp, function test_small_acceptable_error(). Case B passes in results/python_tests.log, results/csim.log and results/full_build.log. The independently replayed captured activation 1 also agrees bit-for-bit: results/transaction_comparison.log and results/transactions/ (input and output data words).

### Protocol and error verification

| Case | Python | C sim | RTL co-sim |
|---|---|---|---|
| PROCESS before CONFIG | PASS | PASS | PASS |
| Zero-length PROCESS | PASS | PASS | PASS |
| Early TLAST | PASS | PASS | PASS |
| Missing final TLAST | PASS | PASS | PASS |
| Invalid CONFIG: zero power step | PASS | PASS | PASS |
| Invalid CONFIG: minimum above initial | PASS | PASS | PASS |
| Invalid CONFIG: clipping threshold | PASS | PASS | PASS |
| Unknown command | PASS | PASS | PASS |
| Fresh activation after tested fatal errors | PASS | PASS | PASS |
| nsamp > 1024 rejected, fresh recovery | PASS | PASS | PASS |
| CONFIG max_clip_count = 1025 | PASS | PASS | PASS |
| CONFIG max_clip_count = 1024; CONFIG/PROCESS/END header TLAST=0 | PASS | PASS | PASS |
| CONFIG max_clip_count = 1024; CONFIG/PROCESS/END header TLAST=1 | PASS | PASS | PASS |
| CONFIG combined errors: zero step precedes range, clip, count | PASS | PASS | PASS |
| CONFIG combined errors: invalid range precedes clip and count | PASS | PASS | PASS |
| CONFIG combined errors: invalid clip precedes count | PASS | PASS | PASS |
| PROCESS before CONFIG with zero length: missing configuration wins | PASS | PASS | PASS |
| PROCESS before CONFIG with oversized length: missing configuration wins | PASS | PASS | PASS |
| Fatal PROCESS after successful PROCESS preserves earlier response only | PASS | PASS | PASS |
| Fresh streams after each additional fatal error | PASS | PASS | PASS |

Evidence: test_model.py; test_revision2.py; testbench.cpp (test_revision2 and check_fresh_recovery); results/python_tests.log; results/csim.log; results/full_build.log. C/RTL co-simulation explicitly finished PASS in the log and in results/pa_controller_cosim.rpt.

### Direct Python / C / RTL transaction comparison

The offline replay script, compare_transactions.py, decodes the actual C-side HLS co-simulation input words and TLAST flags and feeds the existing independent Python model. It packs each predicted response into the implemented 128-bit format and compares the complete word, output TLAST and three status outputs against both captured C and RTL outputs. It additionally checks that C and RTL TKEEP/TSTRB agree and are all ones on each response.

**Result: 48/48 captured activations and all 41 response words matched bit-for-bit; zero mismatched activations.** Evidence: results/transaction_comparison.log, results/transactions/*.dat and compare_transactions.py. These are the new revision-2 RTL co-simulation vectors recorded on the VM, with independently replayed Python expectations.

| Error scenario | Activation | Error code | Offending ID | Matching fresh recovery activation |
|---|---:|---:|---:|---:|
| PROCESS before CONFIG | 10 | 1 | 70 | 11 PASS |
| Zero length | 12 | 2 | 71 | 13 PASS |
| Early TLAST | 14 | 3 | 72 | 15 PASS |
| Missing TLAST | 16 | 4 | 73 | 17 PASS |
| Zero step | 18 | 6 | 0 | 19 PASS |
| Invalid power range | 20 | 7 | 0 | 21 PASS |
| Invalid clipping threshold | 22 | 8 | 0 | 23 PASS |
| Unknown command | 24 | 5 | 74 | 25 PASS |
| Oversized window | 27 | 9 | 101 | 28 PASS |
| CONFIG count 1025 | 34 | 9 | 0 | 35 PASS |
| CONFIG priority: zero step first | 36 | 6 | 0 | 37 PASS |
| CONFIG priority: range first | 38 | 7 | 0 | 39 PASS |
| CONFIG priority: clipping threshold first | 40 | 8 | 0 | 41 PASS |
| PROCESS no CONFIG and zero length | 42 | 1 | 205 | 43 PASS |
| PROCESS no CONFIG and oversized length | 44 | 1 | 206 | 45 PASS |
| Fatal PROCESS preserves earlier response | 46 | 3 | 208 | 47 PASS |

Source for every row: results/transaction_comparison.log. Activations 0–9 and 26 also passed exact comparison. Revision-2 cases 29–31 test below-half, tie and above-half rounding and return raw means 0, 1 and 1. Cases 32–33 test the two header TLAST values with the same complete output word. Activation 46 returns exactly one response for completed transaction 207, none for failed transaction 208, and status error 3 for ID 208. These outcomes are independently asserted in test_revision2.py and testbench.cpp and recorded in results/transactions/ and results/transaction_comparison.log. The log records all activation indices individually. This is exact agreement over the captured suite, not a proof for all possible inputs.


## Assumptions

The original specification delegated packing, command codes, internal widths, the maximum window, and error values. The implemented choices are documented under Interface and Design. The additional max_clip_count limit is 1024; CONFIG uses transaction ID zero for errors. PROCESS emits a single response only after a complete window, so no partial output burst exists on a fatal input error. The chosen validation order is step, range, clipping threshold, count for CONFIG; configuration, zero length, range and sample framing in arrival order for PROCESS. Header TLAST and reserved input bits are not validated by the kernel. The 128-bit sample word uses 64 bits for the four raw I/Q components. AXI-Lite is only control and status. Revision 2 of prompt.md explicitly settles header TLAST, validation priority and fatal PROCESS behavior. Its new test cases were executed in the revision-2 VM run, with every named check and raw transaction comparison passing. The original specification is preserved as prompt_original.md. The II=1 target was revalidated by synthesis. No consequential output or error-behavior decision remains unresolved for the implemented kernel.

## Open Items

- The original prompt (prompt_original.md) requests separate Waveflow schema/host-module deliverables; the submitted source is a portable handwritten Vitis implementation and a Python golden model. Separate generated Waveflow modules are not present.
- End-to-end complex-sample throughput for a fixed window workload and post-route timing were not separately measured; the measured mixed-suite activation interval and theoretical sample-loop rate are reported separately.
- All scenarios required by the revised functional specification have now been exercised. Separate Waveflow generation remains the deliverable gap noted above; the verified Vitis implementation is not represented as a generated Waveflow module.


## Run History

| Run | Prompt | Work executed | Result and evidence |
|---|---|---|---|
| Original implementation (initial submission, Nov. 4) | Original, preserved in prompt_original.md | Source and testbench created; no complete original hardware verification evidence in that submission | Not claimed as a verified run |
| Dec. 20 VM verification | Original specification | Existing unmodified source: Python tests, C simulation, synthesis, Verilog RTL co-simulation | 20/20 Python tests; 28/28 C and RTL checks; results/baseline/python_tests.log, results/baseline/csim.log, results/baseline/full_build.log and results/baseline/pa_controller_cosim.rpt |
| Dec. 20 report recovery | Original specification | Replay captured C/RTL transaction files using compare_transactions.py; no new hardware run | 29 activations, 28 responses, zero mismatches; results/baseline/transaction_comparison.log |
| Dec. 20 revision-2 VM verification | Revision 2 | Expanded C++ and Python test suites exercised previously missing header TLAST, combined-error priorities, rounding and CONFIG-count cases; ran C simulation, synthesis, RTL co-simulation and raw transaction replay via run_revision2.sh | 39/39 Python checks, 47/47 C and RTL checks, 48/48 captured activations and all 41 response words matched; results/python_tests.log, results/csim.log, results/full_build.log, results/pa_controller_cosim.rpt, results/transaction_comparison.log |

No kernel or golden-model arithmetic change was needed: revision 2 added verification cases. The latest HLS estimate is still 6.836 ns with II=1. The mixed-suite average activation interval is now 92 cycles rather than the baseline's 114 cycles; this reflects the changed test mix, not an increase in hardware performance. Historical timing is in results/baseline/pa_controller_cosim.rpt; current timing is in results/pa_controller_cosim.rpt.

### Reproduction

From a clean copy of the take-home directory on the course Linux VM (preserve or rename existing results before the new run):

```bash
source /home/yd2580/hwdesign/.venv/bin/activate
module load /home/shared/modules/xilinx
export WAVEFLOW_VITIS_PATH=/eda/xilinx
bash run_revision2.sh
```

The script runs both Python suites, C simulation, synthesis, RTL co-simulation, copies the timing and synthesis reports and raw C/RTL transaction records, and replays the captured data through the independent golden model. The TCL flows set the top function, FPGA part and 10 ns clock. Generated Vitis project directories are not submitted. To repeat the raw transaction comparison without rerunning the hardware flow:

```bash
python compare_transactions.py
```

The raw files in results/transactions/ are copied from the Vitis project's solution1/sim/tv/cdatafile and rtldatafile directories. Keep them with the comparison log; they are the direct evidence for cross-language agreement.
