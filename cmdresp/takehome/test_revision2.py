"""Independent integer expectations for the extra revision-2 stream cases.

Replay each wire sequence using the existing Python golden model adapter.
The VM co-simulation captures are compared independently by compare_transactions.py.
"""
from compare_transactions import replay

def cfg(initial=250, minimum=180, step=5, threshold=100, clip=24576, count=0):
    return (1 | ((initial & 65535) << 8) | ((minimum & 65535) << 24)
            | (step << 40) | (threshold << 56) | ((clip & 65535) << 89)
            | (count << 105))

def process(tx, n):
    return 2 | (tx << 8) | (n << 24)

def sample(i=0,q=0):
    return ((i & 65535) << 32) | ((q & 65535) << 48)

def response(tx,mean):
    return 0x82 | (tx << 8) | (mean << 24) | (250 << 69)

def expect(name, words, last, output, error=0, tx=0):
    r = replay(words,last)
    assert r == {
        "out_stream_V_data_V": output, "out_stream_V_last_V": [1]*len(output),
        "halted": [int(error!=0)], "error": [error], "offending_tx_id": [tx]
    }, (name,r)
    print(name, "PASS")

def recover(name):
    expect(name+" fresh recovery",[cfg(),process(999,1),0,3],[1,1,1,1],
           [response(999,0)])

def main():
    # All expected means derived as integer ratios, not from the model.
    expect("R2 1/3 rounds to 0", [cfg(),process(201,3),sample(1),0,0,3],
           [1,1,0,0,1,1],[response(201,0)])
    expect("R2 1/2 rounds to 1", [cfg(),process(202,2),sample(1),0,3],
           [1,1,0,1,1],[response(202,1)])
    expect("R2 2/3 rounds to 1", [cfg(),process(203,3),sample(-1),sample(q=1),0,3],
           [1,1,0,0,1,1],[response(203,1)])
    for last in (0,1):
        expect(f"R2 headers TLAST={last}",[cfg(count=1024),process(204,1),0,3],
               [last,last,1,last],[response(204,0)])
    errors = [
        ("CONFIG count 1025",cfg(count=1025),9,0),
        ("CONFIG priority step",cfg(initial=180,minimum=250,step=0,clip=0,count=1025),6,0),
        ("CONFIG priority range",cfg(initial=180,minimum=250,clip=0,count=1025),7,0),
        ("CONFIG priority clip",cfg(clip=0,count=1025),8,0),
        ("PROCESS priority zero",process(205,0),1,205),
        ("PROCESS priority oversized",process(206,1025),1,206),
    ]
    for name,word,error,tx in errors:
        expect("R2 "+name,[word],[1],[],error,tx)
        recover("R2 "+name)
    expect("R2 fatal PROCESS preserves completed response only",
           [cfg(),process(207,1),0,process(208,2),0],
           [1,1,1,1,1],[response(207,0)],3,208)
    recover("R2 fatal PROCESS preserves completed response only")
    # Independent replay of the previously captured oversized-window scenario.
    expect("Oversized PROCESS after CONFIG",[cfg(),process(101,1025)],[1,1],[],9,101)
    recover("Oversized PROCESS after CONFIG")
    print("All additional revision-2 Python checks PASS.")

if __name__ == "__main__":
    main()
