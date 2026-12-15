"""RUAccent: JSON-массив текстов на входе, разметка и измерения в JSON на выходе."""

from __future__ import annotations

import argparse
import json
import resource
import statistics
import sys
import time
from contextlib import redirect_stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--repeat", type=int, default=1)
    args = ap.parse_args()
    if args.threads < 1 or args.repeat < 1:
        ap.error("--threads и --repeat должны быть положительными")
    texts = json.load(sys.stdin)
    with redirect_stdout(sys.stderr):
        result = benchmark(texts, args.threads, args.repeat)
    json.dump(result, sys.stdout, ensure_ascii=False)
    return 0


def benchmark(texts: list[str], threads: int, repeat: int) -> dict:
    import numpy as np
    import onnxruntime as ort

    session_cls = ort.InferenceSession

    class Capped:
        def __init__(self, path, sess_options=None, providers=None, **kw):
            so = sess_options or ort.SessionOptions()
            so.intra_op_num_threads = threads
            so.inter_op_num_threads = 1
            self.s = session_cls(path, sess_options=so, providers=providers, **kw)
            self.names = [i.name for i in self.s.get_inputs()]

        def run(self, output_names, feed, *a, **kw):
            # Некоторые версии CharTokenizer не возвращают этот вход BERT.
            if "token_type_ids" in self.names and "token_type_ids" not in feed:
                feed = {**feed, "token_type_ids": np.zeros_like(feed["input_ids"])}
            return self.s.run(output_names, feed, *a, **kw)

        def __getattr__(self, name):
            return getattr(self.s, name)

    ort.InferenceSession = Capped
    t0 = time.perf_counter()
    from ruaccent import RUAccent

    acc = RUAccent()
    acc.load(omograph_model_size="turbo3.1", use_dictionary=True, tiny_mode=False)
    load_sec = time.perf_counter() - t0
    if texts:
        acc.process_all(texts[0])
    items = []
    for t in texts:
        out, secs = None, []
        for _ in range(repeat):
            s = time.perf_counter()
            out = acc.process_all(t)
            secs.append(time.perf_counter() - s)
        items.append({"text": t, "out": out, "sec": statistics.median(secs)})
    maxrss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    return {"load_sec": load_sec, "maxrss_mb": maxrss, "threads": threads, "items": items}


if __name__ == "__main__":
    sys.exit(main())
