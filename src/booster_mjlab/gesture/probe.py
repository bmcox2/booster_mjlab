"""The words probe: stage 2's go / no-go (motion-vocabulary plan, M2 step 0).

Question: does knowing the **words** help predict which motion word (cluster) a unit is, beyond the audio, the speaker
and the emotion? If not, a learned selector has little to learn that retrieval doesn't already use.

``uv run vocab probe [--library ...] [--clusters 256]``

- Targets: each unit's motion word (k-means on its shape vector, ``descriptors``, fit on training takes), and, as a
  sanity check that words carry gesture information at all, the BEAT2 semantic kind (beat / deictic / iconic /
  metaphoric) of units mostly covered by one annotation.
- Inputs: speaker + emotion (one-hot; always in); audio = the 10 window features of the unit's audio window
  (``analysis.WINDOW_FEATURES``, shifted 0.44 s like retrieval); words = mean GloVe vector of the words in the window
  and of the next 1.3 s (``labels``, reduced to 64 dims each by PCA on training takes); prev = the previous unit's
  motion word in the same clip (what a sequence model also sees).
- Control: the same word features shuffled across units (same distribution, no link to the unit): any "gain" it
  shows is noise or overfitting.
- Split by take, 70 / 15 / 15 (train / val for weight decay / test). Softmax regression (a linear model, torch).
  Reported on test: log-loss (nats per unit; lower is better), perplexity (how many words it is "choosing between"),
  top-1 and top-5 accuracy.
- ``--target movement`` (the sequence-only test, 2026-11-15): motion words from the hands' movement only (each path
  minus its start point, plus energy; no start / end arm poses), so "the hands were already there" can't make words
  predictable. Adds "+ prev pose" (the previous unit's end arm pose, 8 numbers) as a control: what "+ prev" gains on
  top of it is sequence structure (rhythm), not pose continuity.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DATA = Path.home() / "robotics/data/gesture"


@dataclass
class ProbeCfg:
    library: Path = DATA / "library_v1.npz"
    clusters: int = 256
    word_dims: int = 64
    mlp: bool = False
    """Nonlinear check instead: one hidden layer (256, dropout 0.3, early stopping on val) on the deciding comparisons
    (audio vs audio + words vs audio + shuffled words)."""
    target: str = "shape"
    """``shape``: the full shape vector (paths, start / end poses, energy), as V5. ``movement``: paths relative to
    their start + energy, no poses (``movement_vectors``)."""
    history2: bool = False
    """Also the motion word two units back ("+ ... + prev2"): does history beyond one step add anything? If not, a
    sequence model reduces to a one-step transition table, which retrieval's transition cost already approximates."""
    seed: int = 0
    out: Path = Path("logs/gesture/vocab/probe")


def movement_vectors(Z: np.ndarray) -> np.ndarray:
    """Shape vectors (``descriptors.GROUPS`` layout, normalized) -> movement only: each hand path minus its first point
    (7 x 3 each), energy as is. Each path group rescaled to contribute 1.0 to the mean squared distance (as
    ``descriptors.Normalizer`` does), energy keeps its 0.75."""
    from booster_mjlab.gesture import descriptors as D

    off = np.cumsum([0] + [n for _, n in D.GROUPS])
    g = {name: Z[:, off[i]:off[i + 1]] for i, (name, _) in enumerate(D.GROUPS)}
    parts = []
    for side in ("left_path", "right_path"):
        path = g[side].reshape(len(Z), D.PATH_POINTS, 3)
        rel = (path[:, 1:] - path[:, :1]).reshape(len(Z), -1)
        rel = rel - rel.mean(0)
        parts.append(rel / np.sqrt((rel ** 2).sum(1).mean()))
    return np.hstack(parts + [g["energy"]])


def _end_pose(Z: np.ndarray) -> np.ndarray:
    from booster_mjlab.gesture import descriptors as D

    off = np.cumsum([0] + [n for _, n in D.GROUPS])
    i = [name for name, _ in D.GROUPS].index("end_arms")
    return Z[:, off[i]:off[i + 1]]


def _audio_windows(library: Path) -> np.ndarray:
    """(n_units, 10) WINDOW_FEATURES of each unit's audio window (as ``Units`` computes its 4 match features)."""
    from booster_mjlab.gesture.analysis import Lib, summarize

    lib = Lib(library)
    lead = round(0.44 * lib.fps)
    out = np.zeros((len(lib.units), 10))
    for u, (ci, a, b) in enumerate(lib.units):
        o, cl = lib.offset[ci], lib.length[ci]
        a2, b2 = min(a + lead, cl - 1), min(b + lead, cl)
        if b2 - a2 < 5:
            a2, b2 = a, b
        sl = slice(o + a2, o + b2)
        out[u] = summarize(lib.feats[sl], lib.voiced_mask[sl], lib.raw_pitch[sl], lib.fps)
    return np.nan_to_num(out)


def _onehot(x: np.ndarray, cats=None) -> np.ndarray:
    cats = np.unique(x) if cats is None else cats
    return (x[:, None] == cats[None]).astype(np.float32)


def _fit_eval(X, y, n_cls, split, device, wds=(1e-3, 1e-2, 3e-2, 0.1, 0.3, 1.0), steps=400,
              subsets: dict | None = None) -> dict:
    """Softmax regression; weight decay picked on val; test metrics (also log-loss on ``subsets``: name -> boolean
    mask over the test units)."""
    import torch

    tr, va, te = split
    mu, sd = X[tr].mean(0), X[tr].std(0) + 1e-6
    Xt = torch.tensor((X - mu) / sd, dtype=torch.float32, device=device)
    yt = torch.tensor(y, dtype=torch.long, device=device)
    best = None
    for wd in wds:
        torch.manual_seed(0)
        lin = torch.nn.Linear(X.shape[1], n_cls).to(device)
        # Prior-initialized bias: the frequency baseline is where training starts.
        freq = np.bincount(y[tr], minlength=n_cls) + 1.0
        with torch.no_grad():
            lin.bias.copy_(torch.tensor(np.log(freq / freq.sum()), dtype=torch.float32))
            lin.weight.zero_()
        opt = torch.optim.Adam(lin.parameters(), lr=0.02)
        itr = torch.tensor(tr, device=device)
        for _ in range(steps):
            opt.zero_grad()
            loss = torch.nn.functional.cross_entropy(lin(Xt[itr]), yt[itr]) + wd * (lin.weight ** 2).sum()
            loss.backward()
            opt.step()
        with torch.no_grad():
            ll_va = float(torch.nn.functional.cross_entropy(lin(Xt[torch.tensor(va, device=device)]), yt[va]))
        if best is None or ll_va < best[0]:
            best = (ll_va, wd, lin)
    _, wd, lin = best
    with torch.no_grad():
        logits = lin(Xt[torch.tensor(te, device=device)])
        ll = float(torch.nn.functional.cross_entropy(logits, yt[te]))
        top = logits.topk(min(5, n_cls), dim=1).indices.cpu().numpy()
    yte = y[te]
    sub = {}
    if subsets:
        with torch.no_grad():
            per = torch.nn.functional.cross_entropy(logits, yt[te], reduction="none").cpu().numpy()
        sub = {f"logloss_{k}": float(per[m].mean()) for k, m in subsets.items()}
    return {**sub, "logloss": ll, "perplexity": float(np.exp(ll)), "top1": float(np.mean(top[:, 0] == yte)),
            "top5": float(np.mean((top == yte[:, None]).any(1))), "wd": wd}


def _fit_eval_mlp(X, y, n_cls, split, device, hidden=256, epochs=40, seed=0) -> dict:
    import torch

    tr, va, te = split
    mu, sd = X[tr].mean(0), X[tr].std(0) + 1e-6
    Xt = torch.tensor((X - mu) / sd, dtype=torch.float32, device=device)
    yt = torch.tensor(y, dtype=torch.long, device=device)
    torch.manual_seed(seed)
    net = torch.nn.Sequential(torch.nn.Dropout(0.1), torch.nn.Linear(X.shape[1], hidden), torch.nn.ReLU(),
                              torch.nn.Dropout(0.3), torch.nn.Linear(hidden, n_cls)).to(device)
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-2)
    rng = np.random.default_rng(seed)
    best, state, bad = np.inf, None, 0
    for _ in range(epochs):
        net.train()
        for b in np.array_split(rng.permutation(tr), max(1, len(tr) // 1024)):
            opt.zero_grad()
            torch.nn.functional.cross_entropy(net(Xt[b]), yt[b]).backward()
            opt.step()
        net.eval()
        with torch.no_grad():
            v = float(torch.nn.functional.cross_entropy(net(Xt[va]), yt[va]))
        if v < best - 1e-4:
            best, state, bad = v, {k: t.clone() for k, t in net.state_dict().items()}, 0
        else:
            bad += 1
            if bad >= 4:
                break
    net.load_state_dict(state)
    net.eval()
    with torch.no_grad():
        logits = net(Xt[te])
        ll = float(torch.nn.functional.cross_entropy(logits, yt[te]))
        top = logits.topk(min(5, n_cls), dim=1).indices.cpu().numpy()
    return {"logloss": ll, "perplexity": float(np.exp(ll)), "top1": float(np.mean(top[:, 0] == y[te])),
            "top5": float(np.mean((top == y[te][:, None]).any(1)))}


def probe(cfg: ProbeCfg) -> Path:
    import torch
    from scipy.cluster.vq import kmeans2, vq

    from booster_mjlab.gesture.labels import labels_path
    from booster_mjlab.gesture.wordvec import WordVectors

    t0 = time.time()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    L = np.load(cfg.library)
    dz = np.load(cfg.library.with_name(cfg.library.stem + "_descriptors.npz"))
    lab = np.load(labels_path(cfg.library))
    uc = L["unit_clip"].astype(int)
    take, spk = L["clip_take"][uc], L["clip_speaker"][uc]
    n = len(uc)

    rng = np.random.default_rng(cfg.seed)
    takes = rng.permutation(np.unique(take))
    k1, k2 = int(0.70 * len(takes)), int(0.85 * len(takes))
    part = {t: i for i, ts in enumerate((takes[:k1], takes[k1:k2], takes[k2:])) for t in ts}
    which = np.array([part[t] for t in take])
    split = tuple(np.flatnonzero(which == i) for i in range(3))

    Z = dz["shape_z"].astype(np.float64)
    T = movement_vectors(Z) if cfg.target == "movement" else Z
    cent, _ = kmeans2(T[split[0]], cfg.clusters, seed=cfg.seed, minit="++")
    cluster, _ = vq(T, cent)

    base = np.hstack([_onehot(spk), _onehot(lab["emotion"])])
    audio = _audio_windows(cfg.library)
    wv = WordVectors()
    W = np.zeros((n, 2 * wv.dim), np.float32)
    cnt = np.zeros((n, 2), np.float32)
    now_w, next_w = lab["words"], lab["next_words"]  # read once: indexing ``lab[...]`` re-reads the whole array
    for u in range(n):  # content words only: the 3-word windows are mostly "the", "and", "i"
        W[u, :wv.dim], cnt[u, 0] = wv.mean(str(now_w[u]), content_only=True)
        W[u, wv.dim:], cnt[u, 1] = wv.mean(str(next_w[u]), content_only=True)
    words = []
    for half in (slice(0, wv.dim), slice(wv.dim, 2 * wv.dim)):  # PCA on training units, per window
        Wh = W[:, half]
        mu = Wh[split[0]].mean(0)
        _, _, vt = np.linalg.svd(Wh[split[0]] - mu, full_matrices=False)
        words.append((Wh - mu) @ vt[: cfg.word_dims].T)
    words = np.hstack(words + [np.log1p(cnt)])
    shuffled = words[rng.permutation(n)]
    prev_id = np.full(n, cfg.clusters)  # "clip start" token
    ua, ub = L["unit_start"], L["unit_end"]
    cont = np.r_[False, (uc[1:] == uc[:-1]) & (ua[1:] == ub[:-1])]
    prev_id[cont] = cluster[np.flatnonzero(cont) - 1]
    prev = _onehot(prev_id, np.arange(cfg.clusters + 1))
    prev2_id = np.full(n, cfg.clusters)  # two back, same clip and contiguous; else "clip start"
    cont2 = cont & np.r_[False, cont[:-1]]
    prev2_id[cont2] = cluster[np.flatnonzero(cont2) - 2]
    prev2 = _onehot(prev2_id, np.arange(cfg.clusters + 1))
    prev_pose = np.zeros((n, 9), np.float32)  # previous unit's end arm pose + "no previous unit" flag
    prev_pose[cont, :8] = _end_pose(Z)[np.flatnonzero(cont) - 1]
    prev_pose[~cont, 8] = 1
    print(f"[probe] {n} units, {len(np.unique(take))} takes (train / val / test units {[len(s) for s in split]}), "
          f"{cfg.clusters} motion words ({cfg.target}), words known for {100 * np.mean(cnt[:, 0] > 0):.0f}% of units, "
          f"device {device} ({time.time() - t0:.0f} s)")

    sets = {
        "speaker+emotion": [base],
        "+ audio": [base, audio],
        "+ words": [base, words],
        "+ audio + words": [base, audio, words],
        "+ audio + shuffled words": [base, audio, shuffled],
        "+ prev": [base, prev],
        "+ audio + prev": [base, audio, prev],
        "+ audio + words + prev": [base, audio, words, prev],
        "+ audio + prev pose": [base, audio, prev_pose],
        "+ audio + prev pose + prev": [base, audio, prev_pose, prev],
        "+ audio + prev pose + words": [base, audio, prev_pose, words],
    }
    if cfg.history2:
        sets["+ audio + prev pose + prev + prev2"] = [base, audio, prev_pose, prev, prev2]
    if cfg.mlp:
        res = {}
        for name in ("speaker+emotion", "+ audio", "+ audio + words", "+ audio + shuffled words", "+ audio + prev",
                     "+ audio + words + prev", "+ audio + prev pose", "+ audio + prev pose + prev",
                     "+ audio + prev pose + words") + (("+ audio + prev pose + prev + prev2",) if cfg.history2 else ()):
            res[name] = _fit_eval_mlp(np.hstack(sets[name]), cluster, cfg.clusters, split, device)
            print(f"[probe] mlp {name}: {res[name]}", flush=True)
        print(f"\nMLP, test takes ({len(split[2])} units), motion word ({cfg.clusters}):")
        for name, r in res.items():
            print(f"{name:28} {r['logloss']:8.3f} {r['perplexity']:10.1f} {100 * r['top1']:5.1f}% {100 * r['top5']:5.1f}%")
        cfg.out.mkdir(parents=True, exist_ok=True)
        path = cfg.out / f"{time.strftime('%Y-%m-%d_%H-%M')}_{cfg.library.stem}_{cfg.target}_k{cfg.clusters}_s{cfg.seed}_mlp.json"
        path.write_text(json.dumps({"cfg": {k: str(v) for k, v in vars(cfg).items()}, "results": res}, indent=1))
        return path
    results = {"motion_word": {}, "sem_kind": {}}
    freq = np.bincount(cluster[split[0]], minlength=cfg.clusters) + 1.0
    p = freq / freq.sum()
    te = split[2]
    order = np.argsort(-p)
    results["motion_word"]["frequency only"] = {
        "logloss": float(-np.log(p[cluster[te]]).mean()), "perplexity": float(np.exp(-np.log(p[cluster[te]]).mean())),
        "top1": float(np.mean(cluster[te] == order[0])), "top5": float(np.mean(np.isin(cluster[te], order[:5])))}
    semantic = np.isin(lab["sem_kind"], ["deictic", "iconic", "metaphoric"]) & (lab["sem_overlap"] > 0.5)
    subsets = {"semantic": semantic[te]}
    lp = np.log(p)
    results["motion_word"]["frequency only"]["logloss_semantic"] = float(-lp[cluster[te][semantic[te]]].mean())
    for name, parts in sets.items():
        results["motion_word"][name] = _fit_eval(np.hstack(parts), cluster, cfg.clusters, split, device, subsets=subsets)
        print(f"[probe] motion word, {name}: {results['motion_word'][name]}")

    # Sanity target: semantic kind, units mostly covered by one annotation of a gesture kind.
    kinds = np.array(["beat", "deictic", "iconic", "metaphoric"])
    ok = np.isin(lab["sem_kind"], kinds) & (lab["sem_overlap"] > 0.5)
    yk = np.searchsorted(kinds, np.where(ok, lab["sem_kind"], "beat"))
    sub = tuple(s[ok[s]] for s in split)
    fk = np.bincount(yk[sub[0]], minlength=4) + 1.0
    pk = fk / fk.sum()
    results["sem_kind"]["frequency only"] = {"logloss": float(-np.log(pk[yk[sub[2]]]).mean()),
                                             "top1": float(np.mean(yk[sub[2]] == np.argmax(pk)))}
    for name in ("speaker+emotion", "+ audio", "+ words", "+ audio + words", "+ audio + shuffled words"):
        r = _fit_eval(np.hstack(sets[name]), yk, 4, sub, device)
        results["sem_kind"][name] = {k: r[k] for k in ("logloss", "top1", "wd")}

    print(f"\nTest takes ({len(te)} units). Motion word ({cfg.clusters}):")
    print(f"{'inputs':28} {'log-loss':>8} {'perplexity':>10} {'top-1':>6} {'top-5':>6} {'semantic units':>14} {'wd':>5}")
    for name, r in results["motion_word"].items():
        print(f"{name:28} {r['logloss']:8.3f} {r['perplexity']:10.1f} {100 * r['top1']:5.1f}% {100 * r['top5']:5.1f}% "
              f"{r['logloss_semantic']:14.3f} {r.get('wd', float('nan')):5.3g}")
    print(f"(semantic units: {int(semantic[te].sum())} test units mostly covered by a deictic / iconic / metaphoric "
          f"annotation; log-loss on them)")
    print(f"\nSemantic kind (beat / deictic / iconic / metaphoric; {len(sub[2])} test units, "
          f"{', '.join(f'{k} {c}' for k, c in zip(kinds, np.bincount(yk[sub[2]], minlength=4)))}):")
    for name, r in results["sem_kind"].items():
        print(f"{name:28} {r['logloss']:8.3f} {'':10} {100 * r['top1']:5.1f}%")
    cfg.out.mkdir(parents=True, exist_ok=True)
    path = cfg.out / f"{time.strftime('%Y-%m-%d_%H-%M')}_{cfg.library.stem}_{cfg.target}_k{cfg.clusters}_s{cfg.seed}.json"
    path.write_text(json.dumps({"cfg": {k: str(v) for k, v in vars(cfg).items()}, "results": results}, indent=1))
    print(f"[probe] {path} ({time.time() - t0:.0f} s)")
    return path
