"""mst: command-line interface used by the mastering agent."""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import ab as ab_mod
from . import analysis, audio_io, chain as chain_mod, plots, qc as qc_mod, reference


def _load_analyzed(path):
    x, sr, meta = audio_io.load(path)
    return {"label": os.path.splitext(os.path.basename(path))[0], "x": x, "sr": sr,
            "analysis": analysis.analyze(x, sr, meta)}


def _compare_table(tracks) -> str:
    rows = [
        ("integrated LUFS", lambda a: a["loudness"]["integrated_lufs"]),
        ("short-term max", lambda a: a["loudness"]["short_term_max_lufs"]),
        ("LRA (LU)", lambda a: a["loudness"]["lra_lu"]),
        ("true peak dBTP", lambda a: a["peaks"]["true_peak_dbtp"]),
        ("PLR dB", lambda a: a["peaks"]["plr_db"]),
        ("crest dB", lambda a: a["peaks"]["crest_factor_db"]),
        ("correlation", lambda a: a["stereo"]["correlation"]),
        ("side-mid dB", lambda a: a["stereo"]["side_minus_mid_db"]),
        ("mono fold LU", lambda a: a["stereo"]["mono_fold_loss_lu"]),
        ("tilt dB/oct", lambda a: a["tone"]["tilt_db_per_oct_100_10k"]),
    ] + [(f"band {b[0]} dB", lambda a, n=b[0]: a["bands"].get(n, {}).get("level_db")) for b in analysis.BANDS]
    w = max(12, *(len(t["label"]) for t in tracks)) + 2
    out = [" " * 18 + "".join(f"{t['label'][:w - 2]:>{w}}" for t in tracks)]
    for name, fn in rows:
        vals = [fn(t["analysis"]) for t in tracks]
        out.append(f"{name:<18}" + "".join(f"{'n/a' if v is None else format(v, '.2f'):>{w}}" for v in vals))
    return "\n".join(out)


def cmd_analyze(args):
    tracks = [_load_analyzed(p) for p in args.files]
    for t in tracks:
        print(analysis.summary(t["analysis"]))
        if args.ref:
            c, d, s = reference.tonal_delta(t["x"], t["sr"], args.ref)
            print(reference.delta_table(c, d, s))
        print()
    refs = [_load_analyzed(p) for p in args.ref]
    for r in refs:
        r["label"] = "ref:" + r["label"]
    if refs:
        print("References vs track(s):")
        print(_compare_table(tracks + refs))
    if args.json:
        with open(args.json, "w") as f:
            json.dump({t["label"]: t["analysis"] for t in tracks + refs}, f, indent=2)
        print(f"wrote {args.json}")
    if args.plot:
        print(f"wrote {plots.dashboard(tracks + refs, args.plot)}")


def cmd_compare(args):
    tracks = [_load_analyzed(p) for p in args.files]
    print(_compare_table(tracks))
    if args.plot:
        print(f"wrote {plots.dashboard(tracks, args.plot)}")


def cmd_stages(args):
    print(chain_mod.stage_docs())


def cmd_template(args):
    text = json.dumps(chain_mod.TEMPLATE, indent=2)
    if args.output:
        if os.path.exists(args.output):
            sys.exit(f"{args.output} exists; refusing to overwrite")
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        open(args.output, "w").write(text + "\n")
        print(f"wrote {args.output}")
    else:
        print(text)


def cmd_render(args):
    ch = chain_mod.load_chain(args.chain)
    x, sr, meta = audio_io.load(args.input)
    before = analysis.analyze(x, sr, meta)
    y, reports, warns = chain_mod.run_chain(x, sr, ch)
    bits = "float" if args.bits == "float" else int(args.bits)
    audio_io.save(args.output, y, sr, bits)
    y2, sr2, meta2 = audio_io.load(args.output)
    after = analysis.analyze(y2, sr2, meta2)
    side = os.path.splitext(args.output)[0] + ".render.json"
    with open(side, "w") as f:
        json.dump({"input": args.input, "chain": ch, "stages": reports, "warnings": warns,
                   "before": before, "after": after}, f, indent=2)
    print(f"rendered {args.output}  (chain: {ch.get('name', '?')})")
    for r in reports:
        rep = {k: v for k, v in r["report"].items() if k != "applied_curve_db"}
        print(f"  {r['type']:<11} {json.dumps(rep)}")
        if "applied_curve_db" in r["report"]:
            print(f"              curve: {json.dumps(r['report']['applied_curve_db'])}")
    print()
    print(_compare_table([{"label": "mix", "analysis": before}, {"label": "master", "analysis": after}]))
    if after["flags"]:
        print("flags on master:")
        for fl in after["flags"]:
            print(f"  - {fl}")
    for w in warns:
        print(f"WARNING: {w}")
    if args.plot:
        tracks = [{"label": "mix", "x": x, "sr": sr, "analysis": before},
                  {"label": "master", "x": y2, "sr": sr2, "analysis": after}]
        print(f"wrote {plots.dashboard(tracks, args.plot)}")


def cmd_ab(args):
    r = ab_mod.make_ab(args.files, args.output, blind=args.blind, start=args.start, duration=args.duration)
    print(f"loudness-matched to {r['matched_lufs']} LUFS in {r['dir']}")
    for f in r["files"]:
        print(f"  {f['file']}")
    print(f"open {r['player']}")


def cmd_qc(args):
    x, sr, meta = audio_io.load(args.file)
    a = analysis.analyze(x, sr, meta)
    q = qc_mod.run_qc(x, sr, a, args.ceiling, codecs=not args.no_codecs)
    print(qc_mod.format_qc(q))
    if args.json:
        json.dump({"analysis": a, "qc": q}, open(args.json, "w"), indent=2)
    if q["verdict"] == "fail":
        sys.exit(2)


def cmd_deliver(args):
    from . import deliver as deliver_mod

    r = deliver_mod.deliver(args.file, args.output, args.name, args.ceiling)
    print(qc_mod.format_qc(r["qc"]))
    print()
    for o in r["outputs"]:
        print(f"  {o['file']}\n      {o['what']}")
    for n in r["notes"]:
        print(f"  note: {n}")
    print(f"  report: {r['report']}")
    if r["qc"]["verdict"] == "fail":
        print("QC FAILED: do not release these files.")
        sys.exit(2)


def cmd_baseline(args):
    try:
        import matchering as mg
    except ImportError:
        sys.exit("matchering is not installed: run `uv sync --extra baseline`")
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    mg.process(target=args.input, reference=args.reference, results=[mg.pcm24(args.output)])
    print(f"wrote {args.output} (matchering reference-match baseline; compare it, do not ship it blindly)")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mst", description="Mastering toolkit")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("analyze", help="measure files; with --ref, compare tonal balance to references")
    p.add_argument("files", nargs="+")
    p.add_argument("--ref", nargs="*", default=[])
    p.add_argument("--json")
    p.add_argument("--plot", help="write a dashboard PNG")
    p.set_defaults(fn=cmd_analyze)

    p = sub.add_parser("compare", help="side-by-side metrics for several files")
    p.add_argument("files", nargs="+")
    p.add_argument("--plot")
    p.set_defaults(fn=cmd_compare)

    p = sub.add_parser("stages", help="list processing stages and their parameters")
    p.set_defaults(fn=cmd_stages)

    p = sub.add_parser("template", help="print or write a starter chain")
    p.add_argument("-o", "--output")
    p.set_defaults(fn=cmd_template)

    p = sub.add_parser("render", help="run a chain on a mix")
    p.add_argument("input")
    p.add_argument("chain")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--bits", default="24", choices=["16", "24", "float"])
    p.add_argument("--plot")
    p.set_defaults(fn=cmd_render)

    p = sub.add_parser("ab", help="build a loudness-matched listening pack with a player page")
    p.add_argument("files", nargs="+")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--blind", action="store_true")
    p.add_argument("--start", type=float, default=0.0)
    p.add_argument("--duration", type=float)
    p.set_defaults(fn=cmd_ab)

    p = sub.add_parser("qc", help="release quality control (exit code 2 on failure)")
    p.add_argument("file")
    p.add_argument("--ceiling", type=float, default=-1.0)
    p.add_argument("--no-codecs", action="store_true")
    p.add_argument("--json")
    p.set_defaults(fn=cmd_qc)

    p = sub.add_parser("deliver", help="build the release package from an approved master")
    p.add_argument("file")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--ceiling", type=float, default=-1.0)
    p.set_defaults(fn=cmd_deliver)

    p = sub.add_parser("baseline", help="matchering reference-match baseline to benchmark against")
    p.add_argument("input")
    p.add_argument("reference")
    p.add_argument("-o", "--output", required=True)
    p.set_defaults(fn=cmd_baseline)

    args = ap.parse_args(argv)
    try:
        args.fn(args)
    except (chain_mod.ChainError, FileNotFoundError, ValueError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
