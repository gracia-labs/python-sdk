# Gracia Python SDK — Migration Guide (`main` to v1)

This guide updates Python code from `main` to v1 (`graciasdk`). No legacy compatibility shims
remain.

## 1. Symbol Map

| `main` symbol or call | v1 replacement |
| --- | --- |
| `GraciaSDK(width, height, max_splats_count=...)` | `GraciaSDK()` (output size moves to `sdk.view(...)`; GPU capacity grows automatically) |
| `sdk.render(scenes, camera, model_transform=None)` | `sdk.view(scenes, camera, width, height, time=0.0, model_transform=None, wait=True)` |
| `RenderResult` (`out.color`, `out.depth`) | `View` (`view.color`, `view.color8`, `view.depth`, `view.coverage`, `view.flow(ref_time)`) |
| `out.mesh_color` | Removed |
| `scene.is_video` | `scene.is_dynamic` |
| `.guf` files | Removed (supported formats: `.ply` and `.sog` for 3DGS; `.mint` and other supported 4DGS files) |
| macOS 11+ wheel (`macosx_11_0_arm64`) | macOS 14+ Apple silicon wheel (`cp312-abi3-macosx_14_0_arm64`) |

## 2. Behavior Changes

1. **Lazy `View` renders:** `sdk.view(...)` holds scenes, camera, size, time, and transform. Each
   output (`color`, `color8`, `depth`, `coverage`, `flow`) renders on first read and caches until a
   `View` field or scene changes. Outputs that you do not read do not render.
2. **Automatic wait for 4DGS:** By default (`wait=True`), `View` waits up to 30 s for first-frame
   metadata (`scene.wait_ready()`) and up to 5 s for frame data at `view.time`
   (`scene.wait_buffered()`). Pass `wait=False` to skip waits; `view.buffering` reports missing
   data without an exception.
3. **Depth mask:** Use `view.coverage > 0` as the splat mask instead of `view.color[..., 3]`
   (alpha in `.color` is always `1`).
4. **3DGS and 4DGS formats:** `.ply` and `.sog` load as 3DGS. `.mint` and other supported 4DGS
   files load as 4DGS and can expose capture cameras (`scene.cameras`), instance labels
   (`scene.instance_names()`), time-sampled series (`scene.series`), hand models
   (`scene.hand_models`), custom data (`scene.values`, `scene.video_values`, `scene.blobs`), and
   splat attributes (`scene.attributes(time)`).
5. **Package version bump:** Wheels bump from `0.1.0` to `1.0.0`. Upgrade cleanly with
   `pip install --upgrade --find-links wheels graciasdk` or
   `uv pip install --upgrade --find-links wheels graciasdk`.

## 3. Before and After

```python
# main
from graciasdk import GraciaSDK, camera_from_bbox

sdk = GraciaSDK(1024, 1024, max_splats_count=16_000_000)
scene = sdk.load("clip.mint")
scene.wait_ready()
scene.set_time(0.5 * scene.duration())
cam = camera_from_bbox(scene.bbox(), 1024, 1024)
out = sdk.render(scene, cam)
rgba = (out.color.astype("float32").clip(0, 1) * 255).astype("uint8")

# v1
from graciasdk import GraciaSDK, camera_from_bbox

sdk = GraciaSDK()
scene = sdk.load("clip.mint")
cam = camera_from_bbox(scene.bbox(), 1024, 1024)
view = sdk.view(scene, cam, 1024, 1024, time=0.5 * scene.duration())
rgba = view.color8
```

## 4. Verification Checklist

1. Confirm zero legacy calls remain:
   `rg "GraciaSDK\\([^)]|\\b\\.render\\(|mesh_color|is_video" .`
2. Reinstall the v1 wheel cleanly and run a smoke render for both 3DGS and 4DGS scenes.
