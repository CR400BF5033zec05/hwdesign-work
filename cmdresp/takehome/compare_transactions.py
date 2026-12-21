"""Replay recorded Vitis co-simulation input words through the independent model.
Compare complete output data words, TLAST and status for Python/C/RTL.
Compare C/RTL TKEEP and TSTRB additionally. No simulation is rerun.
"""
from pathlib import Path
import re
from golden_model import PAControllerGoldenModel, Config, IQSample

ROOT = Path(__file__).resolve().parent / "results" / "transactions"

def load(prefix, kind, field):
    path = ROOT / f"{prefix}.pa_controller.autotv{kind}_{field}.dat"
    result = {}
    for i, body in re.findall(r"\[\[transaction\]\]\s+(\d+)\s*(.*?)\[\[/transaction\]\]", path.read_text(), re.S):
        result[int(i)] = [int(x, 16) for x in body.split()]
    return result

def bits(word, low, width):
    return (word >> low) & ((1 << width) - 1)

def signed(word, low, width):
    x = bits(word, low, width)
    return x - (1 << width) if x >= 1 << (width-1) else x

def replay(words, last):
    model = PAControllerGoldenModel()
    output = []
    p = 0
    while p < len(words) and not model.halted:
        h = words[p]; p += 1
        cmd = bits(h, 0, 8)
        tx = bits(h, 8, 16)
        if cmd == 1:
            model.configure(Config(signed(h,8,16), signed(h,24,16), bits(h,40,16),
                                   bits(h,56,33), signed(h,89,16), bits(h,105,11)))
        elif cmd == 2:
            n = bits(h,24,16)
            sample_words = words[p:p+n] if model.configured and 1 <= n <= 1024 else []
            samples = [IQSample(*(signed(w, k, 16) for k in (0,16,32,48))) for w in sample_words]
            tl = next((i for i, val in enumerate(last[p:p+len(samples)]) if val), None)
            r = model.process(tx,n,samples,tlast_index=tl)
            p += len(samples)
            if r is not None:
                output.append(0x82 | (r.tx_id<<8) | (r.mean_error_raw<<24) |
                              (r.clip_count<<57) | (int(r.decision)<<68) |
                              ((r.current_power_code & 0xffff)<<69))
        elif cmd == 3:
            model.end()
            break
        else:
            model.unknown_command(tx)
    st = model.status
    return {"out_stream_V_data_V": output,
            "out_stream_V_last_V": [1]*len(output),
            "halted": [int(st.halted)],
            "error": [int(st.error)],
            "offending_tx_id": [st.offending_tx_id or 0]}

def main():
    data = load("c","in","in_stream_V_data_V")
    last = load("c","in","in_stream_V_last_V")
    fields = ["out_stream_V_data_V","out_stream_V_last_V","halted","error","offending_tx_id",
              "out_stream_V_keep_V","out_stream_V_strb_V"]
    c = {f:load("c","out",f) for f in fields}
    rtl = {f:load("rtl","out",f) for f in fields}
    errors = 0
    responses = 0
    print("Activation | Responses | Halted | Error | Offending ID | Python/C/RTL")
    for i in sorted(data):
        expected = replay(data[i],last[i])
        mismatch = [f for f in fields if c[f][i] != rtl[f][i]]
        mismatch += [f+" (Python)" for f,v in expected.items() if v != c[f][i]]
        for f in ("out_stream_V_keep_V","out_stream_V_strb_V"):
            if c[f][i] != [0xffff]*len(expected["out_stream_V_data_V"]):
                mismatch.append(f+" (expected all ones)")
        errors += bool(mismatch)
        responses += len(expected["out_stream_V_data_V"])
        print(f"{i:10} | {len(expected['out_stream_V_data_V']):9} | {expected['halted'][0]:6} | {expected['error'][0]:5} | {expected['offending_tx_id'][0]:12} | " + ("FAIL "+", ".join(mismatch) if mismatch else "PASS"))
    print(f"Activations: {len(data)}; response words: {responses}; mismatched activations: {errors}")
    if errors:
        raise SystemExit(1)
    assert set(last)==set(data)
    assert all(set(x)==set(data) for x in [*c.values(),*rtl.values()])
    print("All captured activations match bit-for-bit.")
if __name__ == "__main__":
    main()
