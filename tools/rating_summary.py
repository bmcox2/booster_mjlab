"""E2 rating summary: per-version means, best picks, paired differences (bootstrap over clips), rater agreement,
notes with screen letters decoded.

Usage: download the ratings doc (ArtifactData list ratings -> JSON), then
    uv run python tools/rating_summary.py <ratings.json> logs/gesture/rating/<round>/key.json
"""
import json, sys, itertools
import numpy as np
d = json.load(open(sys.argv[1])); key = json.load(open(sys.argv[2]))
code = key["codes"]; clipk = key["clips"]
V = sorted(set(code.values()), key=lambda v: (v != "real", v))  # real first; any round's versions
rows = []  # (rater, clip, ver, natural, fit, best)
labels = {}  # set id -> rater name (unique; a set with no name uses its id)
for sid, s in d["sessions"].items():
    lab = s.get("label") or sid
    labels[sid] = lab if lab not in labels.values() else f"{lab}_{sid}"
for sid, s in d["sessions"].items():
    lab = labels[sid]
    print(f"{sid}: label={lab!r} finished={s.get('finished')} clips={len(s['clips'])} {s.get('started')}..{s.get('updated')} final={s.get('final')}")
    for c, r in s["clips"].items():
        for cd, ver in code.items():  # only versions rated on both scales (sets can be empty or half done)
            if r["natural"].get(cd) is not None and r["fit"].get(cd) is not None:
                rows.append((lab, c, ver, r["natural"][cd], r["fit"][cd], r.get("best") == cd))
        if r.get("note"):
            letters = {chr(65+i): code[cd] for i, cd in enumerate(r["order"])}
            print(f"  note {c} ({clipk[c]['speaker']}) [{', '.join(f'{k}={v}' for k,v in letters.items())}]: {r['note']}")
raters = list(dict.fromkeys(r[0] for r in rows))
def tab(f, name):
    print(f"\n{name} (mean 1-5)")
    print("rater".ljust(12) + "".join(v.rjust(12) for v in V))
    for who in raters + ["ALL"]:
        line = who.ljust(12)
        for v in V:
            x = [f(r) for r in rows if r[2] == v and (who == "ALL" or r[0] == who) and f(r) is not None]
            line += f"{np.mean(x):12.2f}"
        print(line)
tab(lambda r: r[3], "Looks natural"); tab(lambda r: r[4], "Fits the speech")
print("\nBest picks (count)")
for who in raters + ["ALL"]:
    print(who.ljust(12) + "".join(f"{sum(r[5] for r in rows if r[2]==v and (who=='ALL' or r[0]==who)):12d}" for v in V))
# paired: per (rater,clip) difference, bootstrap over clips
rng = np.random.default_rng(0)
clips = sorted({r[1] for r in rows})
M = {(r[0], r[1], r[2]): (r[3], r[4]) for r in rows}
print("\nPaired differences (mean over raters x clips; 95% CI bootstrapping clips; wins/ties/losses)")
gen = [v for v in V if v not in ("real", "v0")]
for a, b in [(v, "v0") for v in gen] + list(itertools.combinations(gen[::-1], 2)) + [("real", v) for v in V if v != "real"]:
    for k, nm in [(0,"natural"),(1,"fit")]:
        diff = {c: [M[(w,c,a)][k]-M[(w,c,b)][k] for w in raters if (w,c,a) in M and (w,c,b) in M] for c in clips}
        allv = [x for c in clips for x in diff[c]]
        if not allv: continue
        bs = [np.mean([x for c in rng.choice(clips, len(clips)) for x in diff[c]]) for _ in range(5000)]
        w_ = sum(x>0 for x in allv); t = sum(x==0 for x in allv); l = sum(x<0 for x in allv)
        print(f"  {a:10s} - {b:10s} {nm:8s} {np.mean(allv):+.2f}  [{np.percentile(bs,2.5):+.2f}, {np.percentile(bs,97.5):+.2f}]  {w_}/{t}/{l}")
# agreement: Spearman between raters of per-(clip,ver) scores
from itertools import combinations
print("\nRater agreement (Pearson r over the clip x version scores)")
for k, nm in [(0,"natural"),(1,"fit")]:
    for a, b in combinations(raters, 2):
        both = [(c, v) for c in clips for v in V if (a,c,v) in M and (b,c,v) in M]
        if len(both) < 3: continue
        xa = [M[(a,)+cv][k] for cv in both]; xb = [M[(b,)+cv][k] for cv in both]
        print(f"  {nm:8s} {a} vs {b}: {np.corrcoef(xa,xb)[0,1]:+.2f} ({len(both)} clip x version pairs)")
# per-speaker
print("\nPer speaker, natural / fit (all raters)")
spk = sorted({clipk[c]["speaker"] for c in clips})
for s_ in spk:
    cs = [c for c in clips if clipk[c]["speaker"] == s_]
    print(f"  {s_:10s}" + "".join(f"  {v}:{np.mean([M[(w,c,v)][0] for w in raters for c in cs if (w,c,v) in M]):.1f}/{np.mean([M[(w,c,v)][1] for w in raters for c in cs if (w,c,v) in M]):.1f}" for v in V))
# position bias
print("\nMean natural by screen position (A = first tile):")
pos = {i: [] for i in range(len(code))}
for sid, s in d["sessions"].items():
    for c, r in s["clips"].items():
        for i, cd in enumerate(r["order"]):
            if r["natural"].get(cd) is not None: pos[i].append(r["natural"][cd])
print("  " + "  ".join(f"{chr(65+i)} {np.mean(p):.2f}" for i, p in pos.items() if p))
