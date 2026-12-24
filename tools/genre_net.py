"""Build src/mydj/data/genre_net.npz: the trained network plus a genre layer fitted on labelled songs.

Usage: python tools/genre_net.py genre_cnn.pt lib_emb.npz lib_ids.json labels.json
labels.json maps a song fingerprint to one of mydj.genre.GENRES. The songs' other numbers come from
MyDJ's own genre cache.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from mydj import genre, genrenet

net = torch.load(sys.argv[1], map_location="cpu", weights_only=True)["net"]
emb = np.load(sys.argv[2])["emb"]
ids = json.loads(Path(sys.argv[3]).read_text())
labels = json.loads(Path(sys.argv[4]).read_text(encoding="utf-8"))
X, y = [], []
for z, fp in zip(emb, ids):
    if fp in labels:
        ta = SimpleNamespace(fingerprint=fp, title="")
        d = genre.features(ta, measure=False)
        lang = genre.language(ta, measure=False)
        X.append([*z, *(d.get(k) or 0.0 for k in genrenet.CLUES), *(float(lang == k) for k in genrenet.LANGS)])
        y.append(labels[fp])
sc = StandardScaler().fit(X)
lr = LogisticRegression(C=0.03, max_iter=5000, class_weight="balanced").fit(sc.transform(X), y)
out = Path(genrenet.__file__).parent / "data" / "genre_net.npz"
np.savez_compressed(out, mean=sc.mean_, scale=sc.scale_, coef=lr.coef_, bias=lr.intercept_, genres=np.array(lr.classes_, dtype=str),
                    **{"net." + k: v.numpy().astype(np.float16) if v.dtype == torch.float32 else v.numpy()
                       for k, v in net.items() if not k.startswith("o.")})
print(len(y), "songs,", out.stat().st_size // 1024, "KB")
