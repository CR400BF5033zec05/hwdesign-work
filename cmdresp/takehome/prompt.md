# Adaptive QAM PA Power-Backoff Controller

Build a host-activated Vitis HLS accelerator following the [Waveflow stream_inband example](https://sdrangan.github.io/waveflow/docs/examples/stream_inband/) and the course command-response pattern. Choose command codes, header layouts, packing and file formats yourself. This is a simplified digital PA-backoff controller, not a standards-compliant EVM instrument.

## Operation and requirements

For each comparison of ideal and measured complex QAM samples, compute eI = I_meas − I_ref and eQ = Q_meas − Q_ref. Over a window of N samples compute mean_error = sum(eI² + eQ²)/N. Count a measured complex sample once if either measured component's magnitude is at least the clipping threshold. The window fails if mean_error > error_threshold OR clip_count > max_clip_count; equality passes.

On failure, subtract the configured positive step from the current TX-power code, clamping to the configured minimum. On success leave power unchanged. Do not automatically increase power or end the activation on success. Configuration and power persist across windows in one activation but not across activations. Reset each window's accumulators.

Use signed 16-bit Q1.14 normalized baseband I/Q and clipping threshold (not RF power); error and error threshold are unsigned Q5.28. Widen intermediate operations to avoid overflow; round the mean to nearest with ties away from zero and saturate narrowed results. Power settings are signed 16-bit codes in 0.1 dBm (250 = 25.0 dBm, −50 = −5.0 dBm). The unsigned step is in 0.1 dB. Support 1–1024 complex comparisons per window, with four I/Q values per comparison. Use 128-bit AXI streams and target xc7z020clg400-1 at 10 ns. Aim for one complete complex comparison per clock in the sample loop (II=1, without stalls); separately measure end-to-end latency and activation interval. Report any missed target.

## Commands and parameters

- CONFIG sets initial and minimum power, positive power step, error threshold, positive clipping threshold and maximum clipped count (0–1024). Check validity before using it; minimum cannot exceed initial. Reconfiguration replaces state and resets requested power; no response.
- PROCESS carries a transaction ID and window length followed by exactly N sample records. Require prior valid CONFIG and valid N before consuming sample data. Output one response with echoed ID, raw mean error, clip count, quality decision and updated power.
- END terminates normally without a response. Configuration and data are in-band; AXI-Lite is only host control/status.

## Errors

Distinguish unknown command, PROCESS before CONFIG, zero or oversized window, early or missing final sample TLAST, and each invalid CONFIG condition. Command-header TLAST is ignored for CONFIG, PROCESS and END; a PROCESS header is accepted with TLAST either asserted or deasserted. Reserved input bits are ignored. The host supplies complete data beats with TKEEP and TSTRB asserted; byte masking is outside scope.

If several errors are present, report the first error in the following order: CONFIG: zero step, minimum above initial power, nonpositive clipping threshold, maximum clipping count exceeding 1024. PROCESS: missing configuration, zero length, length exceeding 1024, then incorrect sample TLAST in arrival order.

Fatal errors set halted, error code and offending transaction ID (zero for CONFIG), then return without consuming further input. A fatal PROCESS produces no response for the failed transaction; responses from previously completed transactions remain valid. A fresh host activation with new streams clears status, configuration and power state.

## Verification

Independently check Python against hand-calculated examples with perfect, small and excessive constellation errors; test clipping on both components, repeated backoff, minimum saturation, reconfiguration, equality, signed negative power and rounding ties. Check the 1 and 1024 sample limits and each defined error, followed by a successful fresh activation with new streams. Compare the Python model, C simulation and RTL co-simulation bit for bit, including response fields, status and TLAST. Separately test rounding ties, invalid CONFIG maximum clipping count (1025), both command-header TLAST values, combined invalid CONFIG fields, PROCESS before CONFIG with zero length, and fatal PROCESS with no response. Verify error priority, status and fresh-stream recovery. Run all scenarios in one co-simulation flow; retain raw inputs/outputs and the comparison evidence. Use the same integer representations across models.

## Results and iteration

Write results.md with these seven sections, using their exact headings:

- Interface — selected message layouts, formats, status and error codes.
- Design — processing structure, activation/window state, throughput mechanism.
- Targets — required and achieved values, PASS/FAIL, cited files; include co-simulation latency/interval and synthesis clock, II and utilization even if no numeric target exists.
- Verification — independent reference checks, per-scenario comparison results and recovery status, cited evidence.
- Assumptions — choices for consequential ambiguities.
- Open Items — incomplete, untested or failed requirements.
- Run History — prompt version, changes, commands, and outcomes for each actual run.

Save concise reproducible Tcl scripts and the evidence cited by the report. Generated build directories are not part of the deliverable. Never claim a test passed if it was not run.

## Revision history

| Version | Change | Why |
|---|---|---|
| 1 | Original PA controller specification (preserved in prompt_original.md) | Initial design and verification requirements |
| 2 | Specify ignored header TLAST, ordered error priority and no response for fatal PROCESS; expand targeted tests | Dec. 20 verification and source review identified implicit protocol decisions and missing individual hardware coverage for rounding and CONFIG count limit |

Revision 2 was drafted after the December 20 baseline verification and exercised by the subsequent December 20 revision-2 VM run. The requirements are unchanged from the draft used for that run; this history note records its completion. See the Run History in results.md.
