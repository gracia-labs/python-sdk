# Gracia Python SDK

Python bindings for the Gracia Gaussian-splat renderer. The renderer supports 3DGS (static) and
4DGS (video). The SDK renders on the GPU and returns results as NumPy arrays.

For coding agents that set up this SDK in an application, start with [`AGENTS.md`](AGENTS.md).

This repository ships **prebuilt wheels**. Nothing compiles here.

```text
wheels/              prebuilt graciasdk wheels, one for each platform
examples/gradio/     local UI: load a scene, pick a camera, preview RGB/depth/flow/hands/attributes
examples/notebooks/  video tutorial notebook and requirements.txt
```

## Requirements

- CPython 3.12 or newer (one `cp312-abi3` wheel for each platform covers 3.12, 3.13, 3.14, and later)
- A standard interpreter with the GIL enabled (**free-threaded builds such as `3.13t` and `3.14t`
  are unsupported**)
- GPU and driver: Vulkan on Windows/Linux, Metal on macOS 14 or newer (Apple silicon only; Intel
  Macs are unsupported)
- `numpy` (installed automatically with the wheel)

## Install

```sh
uv pip install --find-links wheels graciasdk
# or
python -m pip install --find-links wheels graciasdk
```

You can also name a wheel file directly:

```sh
uv pip install wheels/graciasdk-0.1.0-cp312-abi3-win_amd64.whl
```

Install straight from GitHub without a clone:

```sh
pip install https://github.com/gracia-labs/python-sdk/raw/main/wheels/graciasdk-0.1.0-cp312-abi3-win_amd64.whl
```

The `cp312` tag is a floor, not an exact version match. Pick the wheel for your host platform:

| Host | Wheel tag in `wheels/` |
| --- | --- |
| Windows x64 | `cp312-abi3-win_amd64` |
| macOS Apple silicon | `cp312-abi3-macosx_14_0_arm64` |
| Linux x64 | `cp312-abi3-manylinux_*_x86_64` |

Only the platforms in `wheels/` are supported. Python 3.11 and older are unsupported.

**Free-threaded Python is unsupported.** The wheels require a GIL-enabled interpreter, so `pip`
rejects them as incompatible on `3.13t`, `3.14t`, and other free-threaded builds. Switch to a
standard interpreter.

## Quickstart

```python
from graciasdk import GraciaSDK, camera_from_bbox

sdk = GraciaSDK()                        # GPU context + renderer — create once
scene = sdk.load("scene.ply")

cam = camera_from_bbox(scene.bbox(), 1024, 1024)
view = sdk.view(scene, cam, 1024, 1024)

view.color8      # (H, W, 4) uint8 RGBA — renders now
view.depth       # (H, W)    float32 raw view-space Z (unnormalized); 0 where nothing was hit
```

Save as PNG:

```python
from PIL import Image

Image.fromarray(view.color8, "RGBA").save("render.png")
```

## Views

A `View` holds scenes, camera, time, and size in Python. Each output renders lazily when you read
it and stays cached until a `View` field or a scene changes. Outputs that you do not read do not
render.

```python
view = sdk.view(scene, cam, 1280, 720, time=0.0)
view.color8          # renders color
view.color8          # returns cached array, no render
view.time = 0.5      # clears cache: next read renders again
view.depth           # renders depth for 0.5, not color
```

Set a field to update the view: `scenes`, `camera`, `width`, `height`, `time`, `model_transform`,
`wait`. Scene mutations (`scene.set_transform`, `scene.set_flag`, `scene.set_uint`) invalidate
their views too; `scene.set_time` does not. An in-place edit of a NumPy array inside `CameraSetup`
or `model_transform` does not clear the cache: assign a new value. Several scenes can share one
view: `sdk.view([scene_a, scene_b], cam, 1024, 1024)`.

The camera aspect must match `width / height`.

## Scene formats

| Extension | Contents |
| --- | --- |
| `.ply` | Static 3DGS |
| `.sog` | Static 3DGS, compressed |
| `.guf` | Static 3DGS |
| `.mint` | 4DGS video |
| Any other | 4DGS video (can also carry capture cameras, instance labels, custom data, series, and splat attributes) |

`.ply`, `.sog`, and `.guf` load as static scenes. Every other file loads as a 4DGS video stream.

## Demo content

Sample scenes: **https://docs.gracia.ai/demo-data**

Download files and load them locally with `sdk.load(...)`. This SDK plays local files only. The
[Apple](https://github.com/gracia-labs/apple-sdk) and
[C/C++](https://github.com/gracia-labs/c-cpp-sdk) SDKs also support HTTP(S) streams.

Demo 4DGS files are for demonstration and evaluation only, not redistribution or publication. See
[CONTENT-LICENSE](CONTENT-LICENSE). For custom 4DGS content, write to support@gracia.ai.

## Video (4DGS)

Video scenes decode in the background. A seek fetches and uploads chunks across decoder turns. By
default, a `View` seeks its videos to `view.time` and waits for frame data before it renders:

```python
scene = sdk.load("path/to/video")
view = sdk.view(scene, cam, 1024, 1024, time=0.5 * scene.duration())
view.color8                               # waits for frame data at that time
```

Wait rules:

- `wait=True` (default) waits up to 30 s for first-frame metadata (`scene.wait_ready()`) and up to
  5 s for target-time frame data (`scene.wait_buffered()`).
- `wait=10.0` (a float) sets the target-time buffer wait to 10 s while `wait_ready()` keeps its
  30 s timeout. To extend the first-frame wait, call `scene.wait_ready(timeout=120.0)` before the
  first read.
- `wait=False` skips both `wait_ready()` and the buffer wait.
- A buffer timeout (or `wait=False`) never raises: `view.buffering` becomes `True`, and the output
  shows an earlier frame or black if nothing has decoded yet. Static scenes never set `buffering`.
- `wait_ready()` raises `RuntimeError` on timeout or immediately for a refused file (unplayable
  file, newer player opset, or head-hash-protected file). `scene.bbox()` and `scene.adaptive_bbox()`
  call `wait_ready()` internally and can block.

Video times round to the nearest microsecond and clamp to `[0, duration - 1e-6]`, so `k / fps`
selects frame `k`. `scene.set_time` clamps to the end only once `duration()` is known.

## Cameras

A `CameraSetup` holds a projection matrix and a camera-to-world transform. Both are `(4, 4)`
column-major `float32` matrices. Projection uses Vulkan clip space (depth in `[0, 1]`, Y flipped).

```python
import math
import numpy as np
from graciasdk import camera_from_bbox, camera_from_colmap, look_at, perspective, make_camera

# Frame the whole scene (default fov_y is math.pi / 2)
cam = camera_from_bbox(scene.bbox(), 1024, 1024, fov_y=math.radians(60))

# Reproduce a COLMAP view (scalar-first qvec = (qw, qx, qy, qz))
cam = camera_from_colmap(qvec, tvec, fx, fy, cx, cy, width, height)

# Custom rig: look_at returns world-to-camera, so invert it for make_camera
view_matrix = look_at(eye=(0, 0, 5), center=(0, 0, 0))
cam = make_camera(
    perspective(math.radians(60), 1.0, 0.1, 100.0),
    np.ascontiguousarray(np.linalg.inv(view_matrix.T).T),
)
```

## Cameras in the scene

A 4DGS video can embed the COLMAP capture cameras. The scene reads them on first access:

```python
scene = sdk.load("path/to/video")

len(scene.cameras)                  # camera count
scene.camera_kinds                  # ("static", "static", ..., "dynamic")
[c.name for c in scene.cameras]     # ("001", "002", ...)

cam = scene.camera("014")           # by name, or scene.camera(13) by index
view = sdk.view(scene, cam, cam.width, cam.height, time=1.5)
```

A `View` accepts a `SceneCamera` directly and evaluates it at `view.time`, moving it with the
scene and video track transforms. `cam.at(time)` returns a `CameraSetup` in track-local video
coordinates (same space as splat rows and series). A plain `CameraSetup` passed to `View` is in
world coordinates.

- A **static** camera holds one pose and ignores `time`.
- A **dynamic** camera holds poses at `cam.times` (seconds), with linear position interpolation and
  shortest-arc rotation interpolation between samples. Gaps or non-finite poses fall back to the
  nearest finite pose (`cam.qvecs` and `cam.tvecs` store non-finite poses as NaN).

Render at the `cam.width / cam.height` aspect ratio to avoid distortion. Static scenes and videos
without camera data return an empty `scene.cameras` tuple; cameras with zero poses are omitted.

## Instances in the scene

A 4DGS video can label each splat with a segmentation instance id. `scene.instance_names()` returns
`{id: name}` and `instance_filter` renders one instance as a mask:

```python
scene.instance_names()                    # {1: "knife_0", 2: "knife_1", ...}
scene.set_uint("instance_filter", 1)      # instance 1 in white, all other splats in black
mask = view.color8[..., 0]
scene.set_uint("instance_filter", 0)      # restore normal colors
```

All splats still participate in occlusion, so foreground splats hide occluded parts of the mask.
Static scenes and unlabeled videos return `{}` and ignore `instance_filter`.

## Series in the scene

A video track can store time-sampled series (for example OpenPose hand keypoints). Samples live in
chunks; times outside any chunk return `None`.

```python
hand = next(s for s in scene.series if s.name == "hand_0")
hand.index, hand.attributes               # 0, (("positions", "F32", (21, 3), "Linear"),)
hand.at(1.5)["positions"]                 # (21, 3) float32 at 1.5 s, or None
hand.at()                                 # attributes at the currently shown video frame
chunk = hand.samples()[0]
chunk.times, chunk.attributes["positions"]

image = view.draw_series()                # copy of view.color8 with OpenPose hands drawn
```

`series.at(time)` seeks and waits like `scene.attributes(time)`. `series.at()` with no time reads
the current frame without seek or wait. With `wait=False`, `None` also indicates missing frame
data. Attribute interpolation follows `"Linear"` (straight line), `"Rotation"` (shortest-arc unit
quaternion `(x, y, z, w)`), `"Step"` (previous sample), or `"Constant"` (one value for the chunk).
NaN marks missing values.

`view.draw_series(image=None)` draws every series in `scene.hand_keypoints` (21-point OpenPose
hands with `HAND_EDGES`) onto a copy of `view.color8` or into `image` in place, transformed by
track, scene, and view matrices. Series `k` uses `SERIES_COLORS[k % 6]`.

`draw_points(image, camera, points, edges)` projects world-space points onto a float `[0, 1]` or
`uint8` 3- or 4-channel image in place without depth test. NaN points and points behind the camera
skip draw. `HAND_EDGES` lists the 20 bones of a 21-keypoint hand.

Static scenes and videos without series report `scene.series` as `()`.

## Hands in the scene

A video can store SOMA-X hand model poses (`soma_hands/<hand>`) and keypoint camera confidence
(`hand_keypoint_confidence/<hand>`). **These series schemas are drafts and can change.**

```python
models = scene.hand_models                      # None when absent
models.hands                                    # ("hand_0", "hand_1")
models.joints_at("hand_0", 1.5)                 # (21, 3), NaN when absent
pose = models.pose_at("hand_0", 1.5)            # HandPose or None
pose.shape.side, pose.shape.bones               # "right", (24,)

image = view.draw_hands()                       # joints and bones over a copy of view.color8
image = view.draw_hands(mesh=True)              # shaded hand mesh and model keypoints
```

`view.draw_hands(image=None, mesh=False, hands=None)` draws into a copy of `view.color8` or into
`image` in place (yellow joints and `HAND_EDGES` by default; shaded mesh and posed keypoints with
`mesh=True`; no depth test).

`mesh=True`, `keypoints_at`, `mesh_at`, `keypoint_track`, and `draw_mesh` require
[SOMA-X](https://github.com/NVlabs/SOMA-X) and Pillow (runs on CPU; downloads assets on first use):

```sh
uv run --find-links wheels --with graciasdk --with pillow --with "py-soma-x @ git+https://github.com/NVlabs/SOMA-X@v0.3.4" your_script.py
```

### Get keypoints and meshes

```python
models.joints_at("hand_0", 1.5)                      # from series joints; no hand model required
models.keypoints_at("hand_0", 1.5)                   # from posed SOMA-X model
models.poser.keypoints(pose)                         # same for an explicit HandPose
times, keypoints = models.keypoint_track("hand_0")   # (N,) seconds and (N, 21, 3)
vertices, faces = models.mesh_at("hand_0", 1.5)      # (V, 3) and (T, 3), or None
```

All outputs are in track-local video coordinates. Between samples, `keypoints_at` and `mesh_at`
derive from one interpolated pose, whereas `joints_at` interpolates each joint linearly and can
differ by a few millimeters in fast motion. `draw_mesh(image, camera, vertices, faces)` draws a
world-space mesh without depth test.

### Get keypoint confidence

```python
from graciasdk import FINGERTIPS, hand_confidence

confidence = scene.keypoint_confidence          # None when absent
confidence.at("hand_0", 1.5)                    # (21,) in HAND_EDGES order

points = next(s for s in scene.series if s.name == "hand_0")
times = np.concatenate([chunk.times for chunk in points.samples()])
values = confidence.at_times("hand_0", times)   # (S, 21)

hand_confidence(confidence.at("hand_0", 1.5))   # mean of 21 keypoints
hand_confidence(values, "min")                  # (F,) weakest keypoint of each frame
hand_confidence(values[:, FINGERTIPS], "seen")  # (F,) share of fingertips seen (> 0)
```

Values range from `0` (unseen by cameras) to `1` (best visibility) and rank camera support (not
probabilities). `hand_confidence(values, aggregate="mean")` reduces the last axis with `"mean"`,
`"median"`, `"min"`, `"max"`, or `"seen"` (`CONFIDENCE_AGGREGATES`).

### Hand series schema

- **OpenPose keypoints (`<hand>`):** series values include `format = "openpose_hand"`; attribute
  `positions` is `float32 (21, 3)` (`"Linear"`) in `HAND_EDGES` order (wrist, then four joints for
  each finger from thumb to little finger).
- **SOMA-X hand models (`soma_hands/<hand>`):** series values state `format = "hand_models"`,
  `version = 2`, `model.name = "soma"`, `model.package`, `model.lod`, `model.assets` (Hugging Face
  repo with `@<revision>`), and `side` (`"left"` or `"right"`).
  - `"Constant"` chunk attributes: `identity` `(20,)`, `scale` `(1,)` (scene units in a meter),
    `bones` `(24,)`, and optional `bone_scales` `(24,)`.
  - Sample `float32` attributes: `rotation` `(4,)` (`"Rotation"` `(x, y, z, w)`), `translation`
    `(3,)` (`"Linear"`), `articulation` `(24, 4)` (`"Rotation"`), and `joints` `(21, 3)` (`"Linear"`).
  - Chunk boundaries share an identical timestamp where the later chunk wins without blend.
  - Model point `x` (meters, wrist origin) maps into the scene as
    `scale * R(rotation) @ x + translation`. `SomaPoser` calls `SOMAHandLayer` with
    `correctives_model_path=None` and `reference_pose=layer.bind_pose_world[:, :3, :3]`.
- **Keypoint confidence (`hand_keypoint_confidence/<hand>`):** values state
  `format = "hand_keypoint_confidence"`, `version = 2`; one attribute `confidence` (`float32 (21,)`,
  `"Linear"`, `[0, 1]`).

## Custom data in the scene

A 4DGS video file and its track can store JSON values and binary blobs:

```python
scene.video_values                        # file-level JSON dict
scene.values                              # track-level JSON dict
scene.blobs                               # (Blob(index=0, key="rig", description="...", size=812), ...)
rig = json.loads(scene.blob(0))
```

Head metadata (`values`, `video_values`, `blobs`) caches after the first read; `scene.blob(index)`
reads the blob bytes from disk on each call. Static scenes and videos with no custom data return
`{}` and `()`. `scene.blob` raises `IndexError` out of range.

## Splat attributes in the scene

`scene.attributes(time, fields=None, wait=True, world=False)` decodes raw splat floats at `time`
without a render:

```python
a = scene.attributes(1.5)                                  # all fields, track-local
a.position.shape, a.sh.shape                               # (N, 3), (N, 45)
a = scene.attributes(1.5, fields=("position", "opacity"))  # unselected fields are None
w = scene.attributes(1.5, world=True)                      # world space (track + scene transform, rotated SH)
np.savez("splats_1.5s.npz", position=a.position, opacity=a.opacity)
```

- Rows list live splats at `time`; `N` changes with time.
- With `world=False` (default), values are in track-local coordinates before track and scene
  transforms. With `world=True`, positions, scales, rotations, and SH apply track and scene
  transforms and drop blurred or faded-out splats.
- `sh` holds 45 floats for each splat (15x `position`); request only the fields that you need.
- Static scenes, `.mint` videos (checked by file bytes, not extension), and unknown field names
  raise `ValueError`.

## API

**`GraciaSDK(max_splats_count=16_000_000)`**
- `.load(path) -> Scene`
- `.view(scenes, camera, width, height, time=0.0, model_transform=None, wait=True) -> View`

**`View`**
- Mutable fields: `.scenes`, `.camera`, `.width`, `.height`, `.time`, `.model_transform`, `.wait`
- `.color` — `(H, W, 4)` `float16` RGBA in `[0, 1]` (alpha is always `1`)
- `.color8` — `(H, W, 4)` `uint8` RGBA
- `.depth` — `(H, W)` `float32`, raw view-space Z (negative in front of camera; `0` where `coverage < 1/255`)
- `.coverage` — `(H, W)` `float32` in `[0, 1]`, accumulated splat opacity (renders with `.depth`)
- `.flow(reference_time) -> FlowResult | None` — optical flow from `.time` to `reference_time`
- `.series -> ((Series, {name: array} | None), ...)`
- `.draw_series(image=None) -> image`
- `.draw_hands(image=None, mesh=False, hands=None) -> image`
- `.camera_setup -> CameraSetup` — camera at `.time` (track-local for `SceneCamera`)
- `.buffering -> bool` — true if an output since the last change missed target-time data

Copy any view array before you mutate it.

**`Scene`**
- `.bbox() -> (min_x, min_y, min_z, max_x, max_y, max_z)` / `.adaptive_bbox()` — blocks on `wait_ready()` for videos
- `.count() -> int` — last rendered frame splat count (`0` before first render on video)
- `.set_transform(m)` — `(4, 4)` column-major `float32` model matrix
- `.set_flag(key, value)` — `"sh3"` (view-dependent color) or `"mip"` (antialias filter; off by default on `.ply`/`.sog`, on by default on `.guf`/`.mint`, track-specified on 4DGS videos until set)
- `.set_uint(key, value)` — `"instance_filter"` (`0` for color, instance id for mask)
- `.instance_names() -> {id: name}`
- `.is_video`, `.duration()`, `.set_time(t)`, `.ready()`, `.wait_ready(timeout=30.0)`, `.is_buffering()`, `.wait_buffered(timeout=5.0, poll=0.001) -> bool`
- `.cameras -> (SceneCamera, ...)`, `.camera_kinds -> ("static" | "dynamic", ...)`, `.camera(name | index) -> SceneCamera`
- `.series -> (Series, ...)` (weakref to `Scene`), `.hand_keypoints -> (Series, ...)`, `.hand_models -> HandModels | None`, `.keypoint_confidence -> KeypointConfidence | None`
- `.values -> dict`, `.video_values -> dict`, `.blobs -> (Blob, ...)`, `.blob(index) -> bytes`
- `.attributes(time, fields=None, wait=True, world=False) -> SplatAttributes`

**`SplatAttributes`** (unrequested fields are `None`)
- `.position` `float32 (N, 3)`, `.scale` `float32 (N, 3)` (linear), `.rotation` `float32 (N, 4)` `(w, x, y, z)`, `.opacity` `float32 (N,)` `[0, 1]`, `.color` `float32 (N, 3)` (`0.5 + C0 * f_dc`), `.sh` `float32 (N, 45)` (`f_rest` order), `.instance` `uint16 (N,)` (`0xFFFF` unlabeled, `0` when no segmentation), `.fade` `float32 (N,)` `[0, 1]` (track fade share), `.buffering` `bool`

**`CameraSetup` and camera builders**
- `CameraSetup(projection, camera_transform)` — `(4, 4)` column-major `float32`
- `make_camera(projection, camera_transform) -> CameraSetup`
- `perspective(fov_y, aspect, near, far, flip_y=True) -> np.ndarray`
- `look_at(eye, center, up=(0.0, 1.0, 0.0)) -> np.ndarray` (world-to-camera; invert before `make_camera`)
- `camera_from_bbox(bbox, width, height, fov_y=math.pi / 2.0) -> CameraSetup`
- `camera_from_colmap(qvec, tvec, fx, fy, cx, cy, width, height, near=0.01, far=100.0) -> CameraSetup`

**`SceneCamera`**
- `.at(time=0.0) -> CameraSetup`, `.name`, `.kind`, `.is_dynamic`, `.poses_count`, `.width`, `.height`, `.model`, `.pinhole` `(fx, fy, cx, cy)`, `.qvecs` `(N, 4)` `float32`, `.tvecs` `(N, 3)` `float32`, `.times` `(N,)` `float64`

**`Series` and `SeriesChunk`**
- `Series`: `.at(time=None, wait=True)`, `.samples() -> (SeriesChunk, ...)`, `.index`, `.name`, `.values`, `.attributes`, `.chunks`
- `SeriesChunk`: `.begin`, `.end`, `.times` `(S,)` `float64`, `.attributes`

**`HandModels`, `HandPose`, `HandShape`, `SomaPoser`, `KeypointConfidence`, `Blob`**
- `HandModels`: `.hands`, `.model`, `.series`, `.joints_at(hand, time)`, `.pose_at(hand, time)`, `.times(hand)`, `.keypoints_at(hand, time)`, `.mesh_at(hand, time)`, `.keypoint_track(hand)`, `.poser` (`SomaPoser`: `.keypoints(pose)`, `.mesh(pose)`, `.faces(side)`)
- `HandPose`: `.shape` (`HandShape`: `.side`, `.identity`, `.scale`, `.bones`, `.bone_scales`), `.articulation` `(24, 3)`, `.rotation` `(3,)`, `.translation` `(3,)`
- `KeypointConfidence`: `.hands`, `.series`, `.at(hand, time)`, `.at_times(hand, times)`
- `hand_confidence(values, aggregate="mean")`, `CONFIDENCE_AGGREGATES`, `FINGERTIPS`
- `Blob`: `.index`, `.key`, `.description`, `.size`

**Draw and flow helpers**
- `draw_points(image, camera, points, edges=(), color=(1.0, 0.25, 0.25), square=6, line=2) -> image` (`HAND_EDGES`, `SERIES_COLORS`)
- `draw_mesh(image, camera, vertices, faces, color=(0.35, 0.67, 0.92), opacity=0.6) -> image` (needs Pillow)
- `flow_colors(flow, coverage, scale=0.0) -> (colors, scale)` — `(H, W, 3)` `uint8` on Middlebury color wheel, multiplied by `coverage` (`0` where `coverage <= 0.01`)
- `draw_flow_arrows(image, flow, coverage, colors, step=28) -> image` — draws flow arrows every `step` pixels where `coverage > 0.1` and motion `> 0.5` px

### Depth display

Multiply normalized `.depth` by `.coverage` for display to remove edge fringes, and use
`.coverage > 0` (not `.color[..., 3]`) as the splat mask:

```python
mask = view.coverage > 0
near, far = view.depth[mask].max(), view.depth[mask].min()   # Z is negative in front
grey = (view.depth - far) / (near - far)
grey *= view.coverage
```

Keep raw `.depth` untouched for metric calculations.

### Flow

`FlowResult` holds `.flow` `(H, W, 2)` `float32` (pixel motion from `view.time` to `reference_time`,
`x` right, `y` down; `0` where `coverage < 1/255`), `.coverage` `(H, W)` `float32` `[0, 1]`, and
`.buffering` `bool`. For videos, `reference_time` must differ from `view.time` (else `ValueError`).
Scenes without splat IDs return `None`.

```python
from graciasdk import draw_flow_arrows, flow_colors

view.time = 1.0
flow = view.flow(1.2)
colors, scale = flow_colors(flow.flow, flow.coverage)
arrows = draw_flow_arrows(view.color8.copy(), flow.flow, flow.coverage, colors)
```

## Examples

### Gradio viewer

[`examples/gradio`](examples/gradio/README.md) is a local UI for static scenes and 4DGS videos
(RGB, depth, flow, embedded cameras, COLMAP cameras, instance masks, OpenPose series, SOMA-X hands,
custom data, and `.npz` splat attribute export):

```sh
cd examples/gradio
uv run --find-links ../../wheels --with graciasdk --with gradio gradio_app.py
```

### Tutorial notebook

[`examples/notebooks/video_dynamic_camera.ipynb`](examples/notebooks/video_dynamic_camera.ipynb)
renders an embedded dynamic camera to H.264 videos (RGB, depth, flow, OpenPose hands, plus optional
keypoint-confidence and SOMA-X hand-model videos) and matplotlib figures (embedded instance masks,
confidence plot, and a close-up hand mesh from the nearest static camera).

Run from the repository root with [`examples/notebooks/requirements.txt`](examples/notebooks/requirements.txt):

```sh
uv run --isolated --no-project --python 3.12 \
  --find-links wheels \
  --with-requirements examples/notebooks/requirements.txt \
  jupyter lab examples/notebooks/video_dynamic_camera.ipynb
```

Set `VIDEO_PATH` in the **Settings** cell before the first run. The video must carry at least one
dynamic camera, at least one static camera, splat IDs for flow, OpenPose hand keypoints, and SOMA-X
hand models.

## Troubleshooting

- **`... is not a supported wheel on this platform`** — Python is older than 3.12, free-threaded
  (`3.13t`, `3.14t`), or the wheel platform tag does not match the host. Check
  `python -c "import sys; print(sys.version)"`.
- **Import fails on a missing shared library** — install with `pip` or `uv`; do not copy files out
  of `site-packages` by hand.
- **New wheel installs, but old API runs (`AttributeError`)** — every wheel keeps version `0.1.0`,
  so caches reuse the old package. Use `pip install --no-cache-dir --force-reinstall --find-links wheels graciasdk`.
  For `uv`, run `uv cache clean graciasdk`, delete unpacked `graciasdk` folders inside
  `$(uv cache dir)/archive-v0`, and pass `--refresh` (see [`AGENTS.md`](AGENTS.md)).
- **Blank or black renders** — for videos, inspect `view.buffering` and raise `view.wait` (or call
  `scene.wait_ready(timeout=...)`). For static scenes, verify framing with `camera_from_bbox`.
- **Frame ignores `view.time`** — `wait=False` was set and decode has not caught up yet
  (`view.buffering` is `True`).
- **GPU initialization fails** — confirm a Vulkan driver (Windows/Linux) or macOS 14+ Apple silicon,
  and detach any GPU debugger.

## Contribute

Bug fixes, new examples, platform fixes, and documentation changes are welcome.

- **MIT-licensed files (Part B of [LICENSE](LICENSE)):** issues and pull requests are welcome.
- **Prebuilt wheels (Part A of [LICENSE](LICENSE)):** open issues with reproduction steps.

When you open a pull request, you agree that your contribution uses the MIT License (Part B of
[LICENSE](LICENSE)).
