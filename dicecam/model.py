"""The face reader: a small machine-learning classifier trained on your dice.

Each squared-up die crop becomes a feature vector (HOG shape features plus a
few colour numbers, so the white and grey dice are told apart), and a support
vector machine learns the labels you gave it: white-1 … white-6, grey-1 … grey-6.
Every photo is also used turned and mirrored 8 ways, so the reader doesn't care
how the die lies. It trains in seconds on the Pi 5 and needs no internet.
"""
import os
import pickle
import random
import time
import warnings

import cv2
import numpy as np
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

from vision import CROP

# newer scikit-learn warns about probability=True; it still works
warnings.filterwarnings("ignore", category=FutureWarning, module="sklearn")

LABELS = [f"white-{v}" for v in range(1, 7)] + [f"grey-{v}" for v in range(1, 7)]
_HOG = cv2.HOGDescriptor((CROP, CROP), (16, 16), (8, 8), (8, 8), 9)


def features(crop):
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    n = cv2.normalize(g, None, 0, 255, cv2.NORM_MINMAX)
    h = _HOG.compute(n).ravel()
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32) / 255
    # colour of the die's rim (outside any sticker) and of the whole crop
    m = np.zeros((CROP, CROP), np.uint8)
    cv2.rectangle(m, (2, 2), (CROP - 3, CROP - 3), 255, 5)
    rim = lab[m.ravel() > 0]
    extra = np.concatenate([rim.mean(0), rim.std(0), lab.mean(0), lab.std(0)]) * 6
    return np.concatenate([h, extra]).astype(np.float32)


def variants(crop):
    for k in range(4):
        r = np.ascontiguousarray(np.rot90(crop, k))
        yield r
        yield np.ascontiguousarray(r[:, ::-1])


def load_samples(folder):
    """{label: [crop, ...]} from folder/<label>/*.png"""
    out = {}
    for lab in LABELS:
        d = os.path.join(folder, lab)
        if not os.path.isdir(d):
            continue
        crops = []
        for f in sorted(os.listdir(d)):
            if f.endswith(".png"):
                im = cv2.imread(os.path.join(d, f))
                if im is not None and im.shape[:2] == (CROP, CROP):
                    crops.append(im)
        if crops:
            out[lab] = crops
    return out


def _fit(items):
    X, y = [], []
    for crop, lab in items:
        for v in variants(crop):
            X.append(features(v))
            y.append(lab)
    clf = make_pipeline(StandardScaler(), SVC(C=10, gamma="scale", probability=True))
    clf.fit(np.array(X), np.array(y))
    return clf


class FaceReader:
    def __init__(self, path):
        self.path = path
        self.clf = None
        self.info = {}
        if os.path.exists(path):
            try:
                with open(path, "rb") as f:
                    saved = pickle.load(f)
                self.clf, self.info = saved["clf"], saved["info"]
            except Exception as e:  # old or broken file: retrain
                print("could not load model:", e)

    @property
    def ready(self):
        return self.clf is not None

    def predict(self, crop):
        p = self.clf.predict_proba(features(crop)[None])[0]
        i = int(np.argmax(p))
        return str(self.clf.classes_[i]), float(p[i])

    def train(self, folder):
        samples = load_samples(folder)
        counts = {k: len(v) for k, v in samples.items()}
        if len(samples) < 2:
            return {"ok": False, "error": "Label at least two different faces first.", "counts": counts}
        items = [(c, lab) for lab, cs in samples.items() for c in cs]

        # Honest accuracy: hold back each original photo's fold, *with* all its
        # turned copies, so the check never sees a photo it trained on.
        acc = None
        if len(items) >= 20 and min(counts.values()) >= 2:
            rng = random.Random(1)
            idx = list(range(len(items)))
            rng.shuffle(idx)
            folds = [idx[i::4] for i in range(4)]
            right = total = 0
            for f in folds:
                held = set(f)
                clf = _fit([items[i] for i in idx if i not in held])
                for i in f:
                    crop, lab = items[i]
                    right += clf.predict(features(crop)[None])[0] == lab
                    total += 1
            acc = right / total

        t = time.time()
        self.clf = _fit(items)
        self.info = {"trained": time.strftime("%Y-%m-%d %H:%M"), "photos": len(items),
                     "counts": counts, "accuracy": acc, "seconds": round(time.time() - t, 1)}
        with open(self.path, "wb") as f:
            pickle.dump({"clf": self.clf, "info": self.info}, f)
        return {"ok": True, **self.info}
