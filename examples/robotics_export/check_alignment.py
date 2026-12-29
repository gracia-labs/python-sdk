"""Check that camera poses and depth agree, by projecting one view into another."""
import json
import sys
from pathlib import Path

import numpy as np


def reproject_error(depth_a, depth_b, pose_a, pose_b, k):
    h, w = depth_a.shape
    v, u = np.nonzero(depth_a > 0)
    z = depth_a[v, u]
    # Pixel to camera A (image rows go down, camera Y goes up, camera looks along negative Z)
    pts = np.stack([(u + 0.5 - k["cx"]) / k["fx"] * z,
                    -(v + 0.5 - k["cy"]) / k["fy"] * z,
                    -z, np.ones_like(z)])
    b = np.linalg.inv(pose_b) @ np.asarray(pose_a) @ pts
    zb = -b[2]
    front = zb > 0
    b, zb = b[:, front], zb[front]
    ub = np.floor(k["fx"] * b[0] / zb + k["cx"]).astype(int)
    vb = np.floor(-k["fy"] * b[1] / zb + k["cy"]).astype(int)
    inside = (ub >= 0) & (ub < w) & (vb >= 0) & (vb < h)
    seen = depth_b[vb[inside], ub[inside]]
    hit = seen > 0
    return np.abs(zb[inside][hit] - seen[hit]) / seen[hit]


def main(root):
    root = Path(root)
    meta = json.loads((root / "meta.json").read_text())
    depth = [np.load(root / f"t00000_c{c:02d}.npz")["depth"] for c in (0, 1)]
    err = reproject_error(*depth, *meta["poses"][:2], meta["intrinsics"])
    if err.size == 0:
        print("FAIL: the two views share no points")
        return
    print(f"points compared: {err.size}")
    print(f"median relative depth error: {np.median(err):.2%}")
    print(f"points within 5 percent: {(err < 0.05).mean():.1%}")


if __name__ == "__main__":
    main(sys.argv[1])
