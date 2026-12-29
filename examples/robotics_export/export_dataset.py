"""Export RGB, depth and camera poses from a Gracia scene."""
import argparse, json, math, time
from pathlib import Path

import numpy as np
from graciasdk import GraciaSDK, look_at, make_camera, perspective


def orbit_rig(bbox, n_cams, fov_y, aspect, distance):
    """Cameras on a horizontal ring, assuming Y is up."""
    lo, hi = np.array(bbox[:3]), np.array(bbox[3:])
    center = (lo + hi) / 2
    radius = float(np.linalg.norm(hi - lo)) / 2
    proj = perspective(fov_y, aspect, radius * 0.01, radius * 20)
    rig = []
    for i in range(n_cams):
        a = 2 * math.pi * i / n_cams
        offset = np.array([math.sin(a), 0.25, math.cos(a)]) * radius * distance
        view = look_at(eye=tuple(center + offset), center=tuple(center))
        c2w = np.linalg.inv(view.T)
        cam = make_camera(proj, np.ascontiguousarray(c2w.T, dtype=np.float32))
        rig.append((cam, c2w))
    return rig


def main():
    p = argparse.ArgumentParser()
    p.add_argument("scene")
    p.add_argument("--out", default="dataset")
    p.add_argument("--cameras", type=int, default=4)
    p.add_argument("--fps", type=int, default=1)
    p.add_argument("--size", type=int, default=512)
    p.add_argument("--distance", type=float, default=1.0)
    args = p.parse_args()

    fov_y = math.radians(60)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    sdk = GraciaSDK(args.size, args.size)
    scene = sdk.load(args.scene)
    if scene.is_video:
        scene.wait_ready(600)
    rig = orbit_rig(scene.bbox(), args.cameras, fov_y, 1.0, args.distance)

    play_fps = 30
    every = max(1, round(play_fps / args.fps))
    steps = int(scene.duration() * play_fps) if scene.is_video else 1

    frames = []
    for step in range(steps):
        t = step / play_fps
        if scene.is_video:
            scene.set_time(t)  # small forward steps, large jumps froze the picture
            sdk.render(scene, rig[0][0])
            time.sleep(1 / play_fps)
        if step % every:
            continue
        t_idx = step // every
        for c_idx, (cam, _) in enumerate(rig):
            r = sdk.render(scene, cam)
            rgb = (np.clip(r.color[..., :3].astype(np.float32), 0, 1) * 255).astype(np.uint8)
            depth = np.where(r.depth < 0, -r.depth, 0).astype(np.float32)
            name = f"t{t_idx:05d}_c{c_idx:02d}.npz"
            np.savez_compressed(out / name, rgb=rgb, depth=depth)
            frames.append({"file": name, "time": t, "camera": c_idx})

    f = args.size / 2 / math.tan(fov_y / 2)
    meta = {
        "intrinsics": {"fx": f, "fy": f, "cx": args.size / 2, "cy": args.size / 2},
        "pose_convention": "camera to world, camera looks down negative Z",
        "depth": "positive view space Z in scene units, 0 is no hit",
        "poses": [c2w.tolist() for _, c2w in rig],
        "frames": frames,
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    print(f"Wrote {len(frames)} frames to {out}")


if __name__ == "__main__":
    main()
