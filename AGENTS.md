# AGENTS.md

This file guides coding agents that set up and integrate `graciasdk`. [`README.md`](README.md) is
the full API reference. Follow this path first to avoid install, cache, buffering, and depth traps.

> Write docs in Simplified Technical English (ASD-STE100): short active sentences, present tense,
> no `-ing` verbs, no contractions, and no `e.g.`, `via`, or `per`.

## 1. Requirements and install

- **Python:** CPython 3.12 or newer with the GIL enabled (free-threaded `3.13t` / `3.14t` builds
  are unsupported). Each wheel uses `cp312-abi3` and installs on 3.12, 3.13, 3.14, and later.
- **GPU:** Vulkan on Windows/Linux, or Metal on macOS 14+ (Apple silicon only; no Intel Macs).
  Headless Linux still requires a real Vulkan GPU and driver. Detach any GPU debugger.
- **Dependencies:** `numpy` installs with the wheel. For SOMA-X hand meshes and posed keypoints,
  also install `pillow` and `py-soma-x @ git+https://github.com/NVlabs/SOMA-X@v0.3.4`.

Install from a local clone:

```sh
uv pip install --find-links wheels graciasdk
# or
python -m pip install --find-links wheels graciasdk
```

Install straight from GitHub without a clone (pick the wheel for your host from `wheels/`):

```sh
pip install https://github.com/gracia-labs/python-sdk/raw/main/wheels/graciasdk-0.1.0-cp312-abi3-win_amd64.whl
```

| Host | Wheel tag in `wheels/` |
| --- | --- |
| Windows x64 | `cp312-abi3-win_amd64` |
| macOS Apple silicon | `cp312-abi3-macosx_14_0_arm64` |
| Linux x64 | `cp312-abi3-manylinux_*_x86_64` |

Quick import check (from repo root):

```sh
uv run --find-links wheels --with graciasdk python -c "import graciasdk; print(graciasdk.__all__)"
```

## 2. Minimal render loop

Create `GraciaSDK()` once (GPU initialization is expensive), load local files (`.ply`, `.sog`, and
`.guf` load as static; all other files load as 4DGS video), and reuse one `View`:

```python
from PIL import Image
from graciasdk import GraciaSDK, camera_from_bbox

sdk = GraciaSDK()                              # create once; optional max_splats_count=16_000_000
scene = sdk.load("scene.ply")                  # local files only
cam = camera_from_bbox(scene.bbox(), 1024, 1024)
view = sdk.view(scene, cam, 1024, 1024, time=0.0)

Image.fromarray(view.color8, "RGBA").save("render.png")
```

For video frames, mutate `view.time` (and `view.camera` if dynamic) in a loop and read only the
outputs that you need (`color8`, `color`, `depth`, `coverage`, `flow(ref_t)`).

## 3. Core rules and traps

- **`View` cache and ownership:** Each output renders lazily on first read and caches until a `View`
  field (`scenes`, `camera`, `width`, `height`, `time`, `model_transform`, `wait`) or a scene
  (`set_transform`, `set_flag`, `set_uint`) changes. An in-place edit of a `CameraSetup` or
  `model_transform` array does not invalidate the cache: assign a new object. `scene.set_time(...)`
  does not invalidate a `View`. Always `.copy()` a view array before you draw into it.
- **Video wait and timeout semantics:**
  - Default `wait=True` waits up to 30 s for first-frame metadata (`wait_ready()`) and up to 5 s
    for frame data (`wait_buffered()`).
  - Numeric `wait=10.0` sets the buffer wait to 10 s only; `wait_ready()` still uses 30 s. For slow
    storage, call `scene.wait_ready(timeout=120.0)` before the first read.
  - `wait=False` skips both `wait_ready()` and buffer wait, never raises, and sets
    `view.buffering = True` when frame data is absent.
  - `scene.bbox()` and `scene.adaptive_bbox()` call `wait_ready()` and can block. Refused files
    (corrupt, newer opset, or head-hash-protected) raise `RuntimeError` immediately in `wait_ready()`.
  - Timestamps round to the nearest microsecond and clamp to `[0, duration - 1e-6]`.
- **Depth and coverage:** `view.depth` holds raw negative view-space Z (`0` where `coverage < 1/255`).
  Mask with `view.coverage > 0`, **never** `view.color[..., 3]` (alpha is always `1`). For display,
  normalize `view.depth` and multiply by `view.coverage` to remove edge fringes; keep raw `.depth`
  for metric measurements.
- **Cameras and coordinate spaces:** Matrices are `(4, 4)` column-major `float32`; projection uses
  Vulkan depth `[0, 1]` with Y flipped; view aspect must match camera aspect.
  - `look_at(...)` returns world-to-camera: invert with `np.linalg.inv(view.T).T` for `make_camera`.
  - `camera_from_colmap(...)` expects scalar-first `qvec = (qw, qx, qy, qz)`.
  - `camera_from_bbox(...)` defaults to `fov_y = math.pi / 2`.
  - Pass a `SceneCamera` straight to `sdk.view(...)` so the pose tracks `view.time` and scene/track
    transforms. `cam.at(t)` and `view.camera_setup` (for `SceneCamera`) are track-local; a plain
    `CameraSetup` passed to `View` is world-space.
- **Feature patterns and limits:**
  - **Splat attributes:** `scene.attributes(t, fields=(...), wait=True, world=False)` returns
    `SplatAttributes` (`position`, `scale`, `rotation` `(w, x, y, z)`, `opacity`, `color`, `sh`
    [45 floats: omit unless needed], `instance`, `fade`, `buffering`). Static scenes and `.mint`
    videos raise `ValueError`.
  - **Instances:** `scene.instance_names()` + `scene.set_uint("instance_filter", id)` (`0` restores
    color; foreground splats still occlude).
  - **Series and hands:** `Series` holds a weak reference to `Scene` (raises `ReferenceError` if the
    scene drops). `view.draw_series()` draws OpenPose hands (`scene.hand_keypoints`, `HAND_EDGES`).
    `view.draw_hands(mesh=True)` needs `py-soma-x` + `pillow` and uses default `wait=True`.
  - **Optical flow:** `view.flow(ref_t)` requires `ref_t != view.time` on video (`ValueError`
    otherwise) and returns `None` if splats carry no IDs.
  - **Unsupported here:** Local files only (no URL streams, no audio, no viewpoints/portals, no
    multi-track metadata). Only `set_flag("sh3" | "mip", bool)` and `set_uint("instance_filter", int)`
    exist.

## 4. Looks broken, but is not

- **New wheel installs, but old API runs (`AttributeError`)** -> Every wheel keeps version `0.1.0`,
  so caches reuse the old file. Clear the cache completely:
  - `pip`: `pip install --no-cache-dir --force-reinstall --find-links wheels graciasdk`
  - `uv` (POSIX): `uv cache clean graciasdk` and delete `graciasdk` trees under `$(uv cache dir)/archive-v0`,
    then run with `--refresh`
  - `uv` (Windows PowerShell): `uv cache clean graciasdk`; remove matching `graciasdk` folders
    under `$(uv cache dir)\archive-v0`, then run with `--refresh`
- **Wheel reports unsupported on this platform** -> Python is older than 3.12, free-threaded
  (`3.13t`/`3.14t`), or wrong OS/CPU.
- **Blank render or frame ignores `view.time`** -> Check `view.buffering` and raise `view.wait` (or
  call `scene.wait_ready(timeout=...)`).
- **GPU init fails (`RuntimeError`)** -> Confirm Vulkan driver (Windows/Linux) or macOS 14+ Apple
  silicon, and detach any GPU debugger.

## 5. Verify setup

```sh
cd examples/gradio
uv run --find-links ../../wheels --with graciasdk --with gradio gradio_app.py
```

---

## Maintain this repository

This is a **distribution repository**: prebuilt wheels (`wheels/`), documentation (`README.md`,
`AGENTS.md`), and examples (`examples/gradio/`, `examples/notebooks/`). Nothing compiles here.

- **Never hand-edit or repackage a wheel.** Wheels carry the compiled extension, `graciasdk/__init__.py`,
  and `graciasdk/hands.py`. Any API change belongs upstream; local patches break `RECORD` hashes and
  are wiped on publish.
- **Keep wheels as plain git binaries (not LFS)** so raw GitHub URL `pip install` works. Never add
  `wheels/` to `.gitignore`, and never delete other platform wheels.
- **Update docs with every API change** in `README.md` and `AGENTS.md`. Do not commit `.venv/`,
  `__pycache__/`, or rendered output.
- **Keep examples light:** Gradio uses `graciasdk`, `gradio` (pulls `pillow`), `numpy`, and
  optional `py-soma-x`. Comment only constraints that code cannot show.
