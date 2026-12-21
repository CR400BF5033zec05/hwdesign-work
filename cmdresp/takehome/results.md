# Adaptive QAM PA Power-Backoff Controller — Verification Results

**Unit 5 command-response mini-project (take-home)**  
**Verification date:** December 20, 2026  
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
| Python functional verification | All tests pass | 20/20 | PASS | results/python_tests.log |
| C simulation | No failed checks | 28/28, 0 failed | PASS | results/csim.log |
| RTL co-simulation | No failed checks | 28/28, 0 failed; Verilog Pass | PASS | results/full_build.log; results/pa_controller_cosim.rpt |
| FPGA part | xc7z020clg400-1 | xc7z020-clg400-1 | PASS | results/pa_controller_Pipeline_VITIS_LOOP_382_2_csynth.rpt |
| Clock target | 10 ns (100 MHz) | Estimated 6.836 ns; estimated Fmax 146.28 MHz | PASS (HLS estimate) | results/pa_controller_csynth.rpt; results/full_build.log |
| Sample-loop initiation interval | II=1 directive (also proposed in the later condensed prompt) | Achieved II=1, iteration latency 4 cycles | PASS | results/pa_controller_Pipeline_VITIS_LOOP_382_2_csynth.rpt |
| 128-bit stream | 128 bits in and out | Both TDATA ports 128 bits | PASS | results/pa_controller_csynth.rpt |
| Maximum window | 1024 samples | Maximum legal window test passed | PASS | results/full_build.log |
| FPGA resource capacity | Fit target device | 2155 LUT, 1856 FF, 2 DSP, 0 BRAM18 | PASS (HLS estimate) | results/pa_controller_csynth.rpt |
| End-to-end throughput | Measure co-simulation interval | Average 114 cycles/activation; 0.877 M activations/s at 100 MHz | Recorded; no numeric end-to-end target specified | results/pa_controller_cosim.rpt |

### Co-simulation timing (10 ns simulation clock)

The top-level kernel handles variable-length command sequences; its static HLS latency is unknown because the outer loop terminates on END or error. Report the measured co-simulation timing rather than interpreting the static question marks as a failure.

| Metric | Min (cycles) | Average (cycles) | Max (cycles) |
|---|---:|---:|---:|
| Top-level activation latency | 4 | 99 | 1088 |
| Top-level activation interval | 18 | 114 | 1102 |

At 100 MHz, latency is 0.04 µs minimum, 0.99 µs average and 10.88 µs maximum. The interval is 0.18 µs minimum, 1.14 µs average and 11.02 µs maximum. The report gives total execution time of 3265 cycles (32.65 µs), and the simulation progress log shows 29 activations. There are 28 named C++ checks; the number of activations need not equal the number of checks.

The reciprocal of the measured average activation interval is 100 MHz / 114 = approximately 877,193 activations/s for this mixed test suite. This is **not** complex-sample throughput: activations may contain different numbers of PROCESS windows, and the suite includes error exits. The sample loop's achieved II=1 supports a theoretical steady-state rate of 100 million complex sample comparisons/s at the target clock with no stream stalls. End-to-end samples/s for a fixed workload was not separately measured. Co-simulation results are simulation-cycle measurements, not laboratory RF measurement.

### HLS resource estimates

| Resource | Used | Available | Utilization |
|---|---:|---:|---:|
| LUT | 2155 | 53200 | 4.05% |
| FF | 1856 | 106400 | 1.74% |
| DSP | 2 | 220 | 0.91% |
| BRAM18 | 0 | 280 | 0% |

The pipelined sample-processing submodule accounts for 408 LUTs, 310 FFs and both DSPs. The unsigned division and remainder units each account for 317 LUTs and 526 FFs; they are notable overhead outside the streaming sample loop. Estimated clock uncertainty is 2.70 ns. Resource counts and Fmax are HLS synthesis estimates, not post-place-and-route measurements.

## Verification

The baseline Python test_model.py was independently executed successfully (20 named tests). The VM logs show successful C simulation and Verilog RTL co-simulation using testbench.cpp, with 28 checks and zero failures in each. The table distinguishes test coverage from the accelerator's own quality-decision PASS/FAIL.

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
| Rounding | Mean-error ties away from zero | PASS | Not separately reported | Not separately reported |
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
| nsamp > 1024 rejected, fresh recovery | Not separately reported | PASS | PASS |
| CONFIG max_clip_count > 1024 | Not separately reported | Not separately reported | Not separately reported |

Evidence: results/python_tests.log; results/csim.log; results/full_build.log. C/RTL co-simulation explicitly finished PASS in the log and in results/pa_controller_cosim.rpt.

### Direct Python / C / RTL transaction comparison

A new offline replay script, compare_transactions.py, decodes the actual C-side HLS co-simulation input words and TLAST flags and feeds the existing independent Python model. It packs each predicted response into the implemented 128-bit format and compares the complete word, output TLAST and three status outputs against both captured C and RTL outputs. It additionally checks that C and RTL TKEEP/TSTRB agree and are all ones on each response.

**Result: 29/29 captured activations and all 28 response words matched bit-for-bit; zero mismatched activations.** Evidence: results/transaction_comparison.log, results/transactions/*.dat and compare_transactions.py. These are recorded co-simulation vectors extracted from the existing verified Vitis project, not fabricated results and not a newly executed RTL simulation.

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

Source for every row: results/transaction_comparison.log. Activations 0–9 and 26 also passed exact comparison. The log records all activation indices individually. This is exact agreement over the captured suite, not a proof for all possible inputs.


## Assumptions

The original specification delegated packing, command codes, internal widths, the maximum window, and error values. The implemented choices are documented under Interface and Design. The additional max_clip_count limit is 1024; CONFIG uses transaction ID zero for errors. PROCESS emits a single response only after a complete window, so no partial output burst exists on a fatal input error. The chosen validation order is step, range, clipping threshold, count for CONFIG; configuration, zero length, range and sample framing in arrival order for PROCESS. Header TLAST and reserved input bits are not validated by the kernel. The 128-bit sample word uses 64 bits for the four raw I/Q components. AXI-Lite is only control and status. Revision 2 of prompt.md explicitly settles header TLAST, validation priority and fatal PROCESS behavior; it is a proposed revision prepared after the December 20 hardware runs, not the prompt used for them; the original is preserved as prompt_original.md. The explicit II=1 sample-loop target was added to the condensed draft after the run; existing synthesis demonstrates this value but no new run under revision 2 is claimed.

## Open Items

- The original prompt (prompt_original.md) requests separate Waveflow schema/host-module deliverables; the submitted source is a portable handwritten Vitis implementation and a Python golden model. Separate generated Waveflow modules are not present.
- Dedicated tests for CONFIG max_clip_count >1024, header TLAST, malformed combined errors, and rounding ties in hardware were not separately identified in the supplied test logs. The captured suite passed exact comparison, but that does not establish coverage of every untested condition.
- End-to-end complex-sample throughput for a fixed window workload and post-route timing were not separately measured; the measured mixed-suite activation interval and theoretical sample-loop rate are reported separately.
- A fresh hardware/agent run using revision 2 has not yet been executed; review and accept the proposed revision before the new run. No historical revision or commit is invented.


## Run History

| Run | Prompt | Work executed | Result and evidence |
|---|---|---|---|
| Original implementation (initial submission, Nov. 4) | Original, preserved in prompt_original.md | Source and testbench created; no complete original hardware verification evidence in that submission | Not claimed as a verified run |
| Dec. 20 VM verification | Original specification | Existing unmodified source: Python tests, C simulation, synthesis, Verilog RTL co-simulation | 20/20 Python tests; 28/28 C and RTL checks; reports in results/ |
| Dec. 20 report recovery | Original specification | Replay captured C/RTL transaction files using compare_transactions.py; no new hardware run | 29 activations, 28 responses, zero mismatches; results/transaction_comparison.log |

No source-code repair was needed for these results. Revision 2 was drafted afterward to make the actual protocol choices explicit and specify the missing tests. No run under revision 2 has been claimed.

### Reproduction
From the project directory (with the course Python environment active):

```bash
module load /home/shared/modules/xilinx
export WAVEFLOW_VITIS_PATH=/eda/xilinx
mkdir -p results
set -o pipefail
python test_model.py | tee results/python_tests.log
/eda/xilinx/2026.1/Vitis/bin/vitis-run --mode hls --tcl run_csim.tcl 2>&1 | tee results/csim.log
/eda/xilinx/2026.1/Vitis/bin/vitis-run --mode hls --tcl run_full.tcl 2>&1 | tee results/full_build.log
cp pa_controller_prj/solution1/syn/report/pa_controller_csynth.rpt results/
cp pa_controller_prj/solution1/sim/report/pa_controller_cosim.rpt results/
cp pa_controller_prj/solution1/sim/report/verilog/lat.rpt results/
cp pa_controller_prj/solution1/syn/report/pa_controller_Pipeline_VITIS_LOOP_382_2_csynth.rpt results/
```

The TCL flows set the top function, FPGA part and 10 ns clock, then run C simulation or C simulation followed by HLS synthesis and Verilog RTL co-simulation. Preserve the cited evidence and original source files alongside this document; the generated Vitis project directory itself is not necessary for submission.

Replay the captured transactions independently with:

```bash
python compare_transactions.py
```

The raw files in results/transactions/ were copied from the Vitis project under solution1/sim/tv/cdatafile and rtldatafile. Keep them with the comparison log; they are the direct evidence for cross-language agreement.

