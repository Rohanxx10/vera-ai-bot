"""Build submission.jsonl from the 30 canonical test pairs and report validator results.

  python tools/make_submission.py --data <expanded_dataset_dir> [--out submission.jsonl]

--data is the folder written by generate_dataset.py (it contains test_pairs.json).
Uses Groq if GROQ_API_KEY is set, otherwise the deterministic template fallback."""
import argparse
import asyncio
import glob
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vera.composer import Deps, compose_message  # noqa: E402
from vera.config import load_settings  # noqa: E402
from vera.llm import LLMClient  # noqa: E402
from vera.selector import select  # noqa: E402


def load_dir(path: str, key: str) -> dict:
    out = {}
    for f in glob.glob(os.path.join(path, "*.json")):
        d = json.load(open(f, encoding="utf-8"))
        out[d[key]] = d
    return out


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default="submission.jsonl")
    args = ap.parse_args()
    s = load_settings()
    deps = Deps(LLMClient(s.groq_api_key, s.model, s.base_url, s.llm_timeout))
    cats = load_dir(os.path.join(args.data, "categories"), "slug")
    mers = load_dir(os.path.join(args.data, "merchants"), "merchant_id")
    custs = load_dir(os.path.join(args.data, "customers"), "customer_id")
    trigs = load_dir(os.path.join(args.data, "triggers"), "id")
    pairs = json.load(open(os.path.join(args.data, "test_pairs.json"), encoding="utf-8"))["pairs"]
    print(f"LLM: {'Groq ' + s.model if deps.llm.enabled else 'DISABLED (template fallback only)'}; pairs: {len(pairs)}")
    rows, weak = [], []
    for p in pairs:
        trig, mer = trigs[p["trigger_id"]], mers[p["merchant_id"]]
        cat = cats[mer["category_slug"]]
        cust = custs.get(p["customer_id"]) if p.get("customer_id") else None
        c = await compose_message(deps, cat, mer, trig, cust, live=False, allow_placeholder_fallback=True,
                                  prev_bodies=[], is_first=True, deadline=time.monotonic() + 25)
        if c is None:
            c_dict = {"body": "", "cta": "none", "send_as": "vera", "suppression_key": trig.get("suppression_key", ""),
                      "rationale": "no usable facts"}
            weak.append((p["test_id"], trig["kind"], "NO MESSAGE"))
            origin, errs, from_trig = "none", ["no message"], False
        else:
            c_dict = c.contract()
            origin, errs = c.origin, c.errors
            a = select(cat, mer, trig, cust, allow_context_fallback=True)
            from_trig = bool(a and a.from_trigger)
            if errs:
                weak.append((p["test_id"], trig["kind"], "validator: " + "; ".join(errs)))
            elif not from_trig:
                weak.append((p["test_id"], trig["kind"], "payload had no detail; anchored on merchant/customer record"))
        rows.append({"test_id": p["test_id"], **c_dict})
        print(f"{p['test_id']} {trig['kind']:<26} origin={origin:<8} trigger_anchor={str(from_trig):<5} "
              f"errors={len(errs)} len={len(c_dict['body'])}")
    with open(args.out, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\nwrote {len(rows)} lines to {args.out}")
    print(f"clean (no validator errors): {sum(1 for r in rows if r['body'])-len([w for w in weak if w[2].startswith('validator') or w[2]=='NO MESSAGE'])}/{len(rows)}")
    print("weakest / needs attention:")
    for w in weak:
        print("  ", *w)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
