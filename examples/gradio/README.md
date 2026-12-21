# Gradio example

Local UI for `graciasdk`: load static scenes or 4DGS videos, frame from the bounding box, embedded
capture cameras, or COLMAP cameras, inspect RGB, depth, and optical flow, isolate segmentation
instances, draw OpenPose series and SOMA-X hand joints or meshes, inspect custom data blobs, and
export raw splat attributes to `.npz`.

## Run

One command (`uv` selects the matching wheel from `wheels/` and installs `gradio`):

```sh
uv run --find-links ../../wheels --with graciasdk --with gradio gradio_app.py
```

Or install into a virtual environment:

```sh
uv venv
uv pip install --find-links ../../wheels graciasdk gradio
.venv/Scripts/python gradio_app.py     # macOS/Linux: .venv/bin/python gradio_app.py
```

The app serves on `127.0.0.1`. Set `GRADIO_SERVER_NAME=0.0.0.0` only on a trusted network.

## Controls

- **Scene:** upload a `.ply`, `.sog`, `.guf` (static), or 4DGS video file, or type a local file
  path in the path box. Video scenes display the `T` time slider.
- **Scene camera:** `Bounding box` frames the whole scene. Videos with capture cameras list them by
  name and kind (`static` or `dynamic`). A dynamic camera interpolates between its timestamps
  (`cam.times`) as `T` moves (with nearest-finite fallback for gaps or NaN poses). Keep
  `Bounding box` active to use uploaded COLMAP files instead.
- **COLMAP:** upload `images.bin` and `cameras.bin` together to step through reconstruction cameras.
- **Mode:** `RGB`, `Depth`, `Flow`, or `Flow arrows`. The app reuses one `View` and reads only the
  active output (`color8`, `depth`, or `flow`). Scenes without splat IDs show `no flow in this scene`
  with an empty preview.
- **Flow to T:** target time for optical flow. When `Flow to T` equals `T`, the preview stays empty
  and reports `Flow to T is T`.
- **Flow colors:** `Flow` maps pixel motion direction onto the Middlebury color wheel (95th
  percentile motion = full saturation, zero motion = white, low coverage = black). `Flow arrows`
  draws arrows every 28 pixels over RGB.
- **Class:** appears on videos with segmentation. Pick an instance to render it white on black
  (with occlusion) or `All classes` for color.
- **Custom data:** appears on videos with custom values or blobs. `Values and all blobs` shows file
  and track JSON (`video_values`, `values`) and lists all blobs. Pick a blob to inspect it as JSON,
  text, hex preview, or image.
- **Attributes:** appears on video scenes with decoded splat attributes (not `.mint`). Select
  fields, optionally enter comma- or space-separated times in `Times (s)`, and click
  `Read the raw floats` to inspect ranges, preview the first 100 splats, and download one `.npz`
  file for each time (`sh` starts off because it holds 45 floats for each splat).
- **Series:** appears on videos with OpenPose hand series (`scene.hand_keypoints`). Draws hands and
  bones in series colors (`view.draw_series`).
- **Hand models:** appears on videos with SOMA-X hand models (`scene.hand_models`). Draws hand
  joints and bones (`view.draw_hands`).
- **Hand mesh:** draws the shaded SOMA-X hand mesh and model keypoints instead of joints. Add
  `--with "py-soma-x @ git+https://github.com/NVlabs/SOMA-X@v0.3.4"` to the `uv run` command.

The app renders at the camera aspect ratio with a 1536 px long edge (square for `Bounding box`). A
Vulkan (Windows/Linux) or Metal (macOS 14+ Apple silicon) GPU is required.
