"""Make a GIF with color and depth side by side, orbiting while time advances."""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def main(root):
    root = Path(root)
    meta = json.loads((root / "meta.json").read_text())
    n_cams = len(meta["poses"])
    n_times = len(meta["frames"]) // n_cams
    picks = [np.load(root / f"t{i * n_times // n_cams:05d}_c{i:02d}.npz") for i in range(n_cams)]
    picks = [(p["rgb"], p["depth"]) for p in picks]
    hits = np.concatenate([d[d > 0] for _, d in picks])
    near, far = np.percentile(hits, [2, 98])
    images = []
    for rgb, depth in picks:
        # Near is bright, far is dark, empty is black
        gray = np.clip((far - depth) / max(far - near, 1e-6), 0, 1) * 225 + 30
        gray = np.where(depth > 0, gray, 0).astype(np.uint8)
        images.append(Image.fromarray(np.hstack([rgb, np.dstack([gray] * 3)])))
    images[0].save(root / "demo.gif", save_all=True, append_images=images[1:], duration=100, loop=0)
    print(f"Wrote {root / 'demo.gif'}")


if __name__ == "__main__":
    main(sys.argv[1])
