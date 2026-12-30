#!/usr/bin/env python3
"""Local Gradio UI for graciasdk: render splats with camera controls."""

from __future__ import annotations

import io
import json
import math
import os
import struct
import tempfile
import time
import traceback
from dataclasses import dataclass
from pathlib import Path

import gradio as gr
import numpy as np
from PIL import Image

from graciasdk import GraciaSDK, camera_from_bbox, camera_from_colmap, draw_flow_arrows, flow_colors

# ── COLMAP binary loader ──────────────────────────────────────────────────────

_COLMAP_NUM_PARAMS = {0: 3, 1: 4, 2: 4, 3: 5, 4: 8, 5: 8, 6: 12, 7: 5, 8: 4, 9: 5, 10: 12}


@dataclass
class _ColmapCam:
    image_id: int
    name: str
    qvec: np.ndarray
    tvec: np.ndarray
    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float


def _load_colmap(images_bin: Path, cameras_bin: Path) -> list[_ColmapCam]:
    intrinsics: dict[int, dict] = {}
    with open(cameras_bin, "rb") as f:
        for _ in range(struct.unpack("<Q", f.read(8))[0]):
            cid, mid, w, h = struct.unpack("<iiqq", f.read(24))
            np_ = _COLMAP_NUM_PARAMS.get(mid, 4)
            params = struct.unpack(f"<{np_}d", f.read(8 * np_))
            if mid in (0, 2, 8):
                intrinsics[cid] = dict(w=w, h=h, fx=params[0], fy=params[0], cx=params[1], cy=params[2])
            else:
                intrinsics[cid] = dict(w=w, h=h, fx=params[0], fy=params[1], cx=params[2], cy=params[3])

    result: list[_ColmapCam] = []
    with open(images_bin, "rb") as f:
        for _ in range(struct.unpack("<Q", f.read(8))[0]):
            img_id = struct.unpack("<i", f.read(4))[0]
            qvec = np.array(struct.unpack("<4d", f.read(32)), dtype=np.float64)
            tvec = np.array(struct.unpack("<3d", f.read(24)), dtype=np.float64)
            cam_id = struct.unpack("<i", f.read(4))[0]
            name = b"".join(iter(lambda: f.read(1), b"\x00")).decode()
            n2d = struct.unpack("<Q", f.read(8))[0]
            f.read(n2d * 24)
            intr = intrinsics[cam_id]
            result.append(_ColmapCam(
                image_id=img_id, name=name, qvec=qvec, tvec=tvec,
                width=intr["w"], height=intr["h"],
                fx=intr["fx"], fy=intr["fy"], cx=intr["cx"], cy=intr["cy"],
            ))
    result.sort(key=lambda c: c.name)
    return result


# ── App state ─────────────────────────────────────────────────────────────────

_LONG_SIDE = 1536   # the render's longer side: the preview's size, so nothing renders that the page scales away
_FOV = math.radians(60)
_BBOX = -1
_FLOW_MODES = ("Flow", "Flow arrows")
_ATTRIBUTES = ("position", "scale", "rotation", "opacity", "color", "sh", "instance")
_TABLE_ROWS = 100

_sdk: GraciaSDK | None = None
_scene = None
_view = None
_bbox_camera = None
_colmap_cameras: list[_ColmapCam] = []
_colmap_setups: dict[str, object] = {}


def _init() -> GraciaSDK:
    global _sdk
    if _sdk is None:
        _sdk = GraciaSDK()
    return _sdk


def _fit(width: int, height: int) -> tuple[int, int]:
    """The render size with the aspect ratio of the source image and ``_LONG_SIDE`` as its longer side."""
    scale = _LONG_SIDE / max(width, height)
    return max(1, round(width * scale)), max(1, round(height * scale))


# ── Handlers ──────────────────────────────────────────────────────────────────

def _instance_update():
    names = sorted(_scene.instance_names().items()) if _scene else []
    choices = [("All classes", 0)] + [(name, iid) for iid, name in names]
    return gr.update(choices=choices, value=0, visible=bool(names))


def _camera_update():
    cameras = _scene.cameras if _scene else ()
    choices = [("Bounding box", _BBOX)] + [(f"{c.name} ({c.kind})", i) for i, c in enumerate(cameras)]
    label = f"Scene camera ({len(cameras)} in the file)" if cameras else "Scene camera (none in the file)"
    return gr.update(choices=choices, value=_BBOX, label=label, visible=_scene is not None)


def _scene_updates():
    """The time, the flow time, the attributes, the custom data and the hand models show for a 4DGS scene only."""
    dynamic = bool(_scene and _scene.is_dynamic)
    points = bool(_scene and _scene.hand_keypoints)
    return (gr.update(visible=dynamic), gr.update(visible=dynamic),
            _instance_update(), _camera_update(), gr.update(value=False, visible=points), _data_update(),
            gr.update(visible=dynamic), *_hands_updates())


def _hands_updates():
    """The hand models of the video and the choice of a mesh, both off at first."""
    shown = bool(_scene and _scene.hand_models)
    return gr.update(value=False, visible=shown), gr.update(value=False, visible=shown)


def _data_update():
    """The choice of the values and of every blob, then each blob in the order of the file."""
    blobs = _scene.blobs if _scene else ()
    shown = bool(_scene and (blobs or _scene.values or _scene.video_values))
    choices = [("Values and all blobs", -1)] + [(f"{b.index}: {b.key}", b.index) for b in blobs]
    return gr.update(choices=choices, value=-1, visible=shown)


def _shown(data: bytes):
    """The bytes of an entry as a picture, or as Markdown: JSON, text, or the first bytes in hex."""
    try:
        return Image.open(io.BytesIO(data)), "a picture, in the gallery below"
    except Exception:
        pass
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, f"`{data[:64].hex(' ')}{' …' if len(data) > 64 else ''}`"
    try:
        return None, f"```json\n{json.dumps(json.loads(text), indent=2)}\n```"
    except ValueError:
        return None, f"> {text}"


def show_custom_data(index: int | None):
    """The values of the file and of its track with the list of the blobs, or one blob with its bytes."""
    blobs = _scene.blobs if _scene else ()
    values = {"Values of the file": _scene.video_values, "Values of the track": _scene.values} if _scene else {}
    if not blobs and not any(values.values()):
        return gr.update(value="", visible=False), gr.update(value=[], visible=False)
    if index is None or index < 0:
        lines = [f"**{title}**\n\n```json\n{json.dumps(v, indent=2)}\n```" for title, v in values.items() if v]
        lines += [f"**{len(blobs)}** {'blob' if len(blobs) == 1 else 'blobs'}"]
        lines += [f"- {b.index}: `{b.key}`, {b.description or 'no description'}, {b.size:,} bytes" for b in blobs]
        return gr.update(value="\n\n".join(lines), visible=True), gr.update(value=[], visible=False)
    blob = blobs[index]
    picture, shown = _shown(_scene.blob(index))
    text = f"**{blob.index}: `{blob.key}`**, {blob.description or 'no description'}, {blob.size:,} bytes\n\n{shown}"
    pictures = [(picture, blob.description)] if picture is not None else []
    return gr.update(value=text, visible=True), gr.update(value=pictures, visible=bool(pictures))


def _readable(path: Path) -> bool:
    """Whether the file opens for reading within 30 s: a copy that Windows still holds right after it was written does not."""
    for _ in range(300):
        try:
            with open(path, "rb"):
                return True
        except PermissionError:
            time.sleep(0.1)
    return False


def load_scene(file_path: str | None):
    global _scene, _view, _bbox_camera
    _scene, _view, _bbox_camera = None, None, None
    file_path = (file_path or "").strip().strip('"')
    if file_path and Path(file_path).is_file() and _readable(Path(file_path)):
        try:
            scene = _init().load(file_path)
            scene.wait_ready()
            _scene = scene
        except Exception as e:
            traceback.print_exc()
            gr.Warning(f"{Path(file_path).name} does not load: {e}")
    return _scene_updates()


def load_colmap(files: list[str] | None):
    global _colmap_cameras, _colmap_setups
    _colmap_cameras, _colmap_setups = [], {}
    if not files:
        return gr.update(choices=[], value=None, visible=False), ""

    by_name = {Path(f).name.lower(): Path(f) for f in files}
    images_bin, cameras_bin = by_name.get("images.bin"), by_name.get("cameras.bin")

    if not images_bin or not cameras_bin:
        have = "images.bin" if images_bin else ("cameras.bin" if cameras_bin else "?")
        need = "cameras.bin" if images_bin else "images.bin"
        return gr.update(choices=[], value=None, visible=False), f"Got {have}, need {need}"

    try:
        _colmap_cameras = _load_colmap(images_bin, cameras_bin)
    except Exception as e:
        return gr.update(choices=[], value=None, visible=False), f"Error: {e}"

    choices = [c.name for c in _colmap_cameras]
    return (
        gr.update(choices=choices, value=choices[0] if choices else None, visible=True),
        f"Loaded {len(_colmap_cameras)} cameras",
    )


def _clip_seconds(video_time: float) -> float:
    """The seconds of a slider, a part of the clip; the scene holds its end, which plays no frame, to its last microsecond."""
    return float(video_time) * _scene.duration() if _scene and _scene.is_dynamic else 0.0


def _camera(colmap_name: str | None, camera_index: int | None):
    """The camera, its render size, and what the camera box states: a scene camera, then a COLMAP one, then the bounding box."""
    global _bbox_camera
    cameras = _scene.cameras
    if camera_index is not None and 0 <= camera_index < len(cameras):
        sc = cameras[camera_index]
        fx, fy, cx, cy = sc.pinhole
        poses = f"{sc.poses_count} poses from {sc.times[0]:.2f} s to {sc.times[-1]:.2f} s" if sc.is_dynamic else "one pose"
        return sc, _fit(sc.width, sc.height), (f"scene camera {sc.name} ({sc.kind})  {sc.width}×{sc.height}\n"
                                               f"fx={fx:.1f}  fy={fy:.1f}  cx={cx:.1f}  cy={cy:.1f}\n{poses}")
    cc = next((c for c in _colmap_cameras if c.name == colmap_name), None)
    if cc:
        if cc.name not in _colmap_setups:
            _colmap_setups[cc.name] = camera_from_colmap(qvec=cc.qvec, tvec=cc.tvec, fx=cc.fx, fy=cc.fy, cx=cc.cx,
                                                         cy=cc.cy, width=cc.width, height=cc.height)
        return _colmap_setups[cc.name], _fit(cc.width, cc.height), (
            f"{cc.name}  {cc.width}×{cc.height}\n"
            f"fx={cc.fx:.1f}  fy={cc.fy:.1f}  cx={cc.cx:.1f}  cy={cc.cy:.1f}\n"
            f"qvec=[{cc.qvec[0]:.4f}, {cc.qvec[1]:.4f}, {cc.qvec[2]:.4f}, {cc.qvec[3]:.4f}]\n"
            f"tvec=[{cc.tvec[0]:.3f}, {cc.tvec[1]:.3f}, {cc.tvec[2]:.3f}]")
    if _bbox_camera is None:
        _bbox_camera = camera_from_bbox(_scene.bbox(), _LONG_SIDE, _LONG_SIDE, fov_y=_FOV)
    return _bbox_camera, (_LONG_SIDE, _LONG_SIDE), f"bounding box camera  fov={math.degrees(_FOV):.0f}°"


def _depth_image(depth: np.ndarray, coverage: np.ndarray) -> np.ndarray:
    """Depth is a ratio, thus a barely covered pixel gets a full-strength value and the edges get a hard fringe.
    Multiply by the coverage to give the edges the same falloff that the colour has."""
    mask = depth != 0
    g = np.zeros(depth.shape, dtype=np.float32)
    if mask.any():
        v = depth[mask]
        lo, hi = float(v.min()), float(v.max())
        g[mask] = (v - lo) / (hi - lo) if hi > lo else 1.0
    g *= np.clip(coverage, 0.0, 1.0)
    return (g * 255.0).astype(np.uint8)


def render(video_time: float, mode: str, colmap_name: str | None, instance_id: int | None, camera_index: int | None,
           series: bool, flow_time: float, hands: bool, hands_mesh: bool):
    global _view
    if _scene is None:
        return None, ""
    camera, (width, height), info = _camera(colmap_name, camera_index)
    t = _clip_seconds(video_time)
    if _view is None:
        _view = _init().view(_scene, camera, width, height, time=t)
    _view.camera, _view.width, _view.height, _view.time = camera, width, height, t

    try:
        image, note = _output(mode, bool(series), flow_time, bool(hands), bool(hands_mesh))
    except Exception as e:
        return None, f"{info}\n{e}"
    if _view.buffering:
        note = f"{note}\nbuffering: the data for this time did not arrive".strip()
    return image, f"{info}\n{note}".strip()


def _output(mode: str, series: bool, flow_time: float, hands: bool, hands_mesh: bool):
    """The image of the mode with the points of the series and the hands over it when asked, and a note."""
    image, note = _mode_image(mode, flow_time)
    hands = hands or hands_mesh
    if image is not None and (series or hands):
        image = np.repeat(image[..., None], 3, axis=2) if image.ndim == 2 else image.copy()
        if series:
            _view.draw_series(image)
        if hands:
            _view.draw_hands(image, mesh=hands_mesh)
    return image, note


def _mode_image(mode: str, flow_time: float):
    """The image of the mode and a note; only the output the mode shows renders."""
    if mode == "Depth":
        return _depth_image(_view.depth, _view.coverage), ""
    if mode not in _FLOW_MODES:
        return _view.color8, ""

    reference = _clip_seconds(flow_time)
    if _scene.is_dynamic and reference == _view.time:
        return None, "Flow to T is T"
    flow = _view.flow(reference)
    if flow is None:
        return None, "no flow in this scene"
    colors, scale = flow_colors(flow.flow, flow.coverage)
    note = f"flow scale {scale:.2f} px, {float((flow.coverage > 0.01).mean()):.1%} covered"
    if mode == "Flow":
        return colors, note
    return draw_flow_arrows(_view.color8.copy(), flow.flow, flow.coverage, colors), note


def set_instance(instance_id: int | None):
    if _scene is not None:
        _scene.set_uint("instance_filter", int(instance_id or 0))


def _times(video_time: float, times: str) -> list[float]:
    """The seconds of the box, or the time of the ``T`` slider when the box is empty."""
    listed = [float(t) for t in times.replace(",", " ").split()]
    return listed or [_clip_seconds(video_time)]


def _columns(name: str, values: np.ndarray) -> list[str]:
    return [name] if values.ndim == 1 else [f"{name}[{i}]" for i in range(values.shape[1])]


def _summary(t: float, buffering: bool, arrays: dict[str, np.ndarray]) -> str:
    rows = len(next(iter(arrays.values()))) if arrays else 0
    lines = [f"**{t:.6f} s**: {rows:,} splats{' (buffering)' if buffering else ''}"]
    for name, values in arrays.items():
        span = f", from {values.min():.6g} to {values.max():.6g}" if len(values) else ""
        lines.append(f"- `{name}` {values.dtype} {tuple(values.shape)}{span}")
    return "\n".join(lines)


def read_attributes(video_time: float, times: str, fields: list[str]):
    """The raw floats of the splats at each time: a summary, the first rows of the first time, and an ``.npz`` file a time."""
    if not (_scene and _scene.is_dynamic):
        return "", gr.update(value=None, visible=False), None
    try:
        seconds = _times(video_time, times)
    except ValueError:
        return "Times are seconds, separated by commas or spaces", gr.update(value=None, visible=False), None
    folder = Path(tempfile.mkdtemp(prefix="graciasdk-attributes-"))
    asked = [f for f in _ATTRIBUTES if f in fields]
    summaries, files, table = [], [], None
    for t in seconds:
        attributes = _scene.attributes(t, fields=asked)
        arrays = {f: getattr(attributes, f) for f in asked if getattr(attributes, f) is not None}
        path = folder / f"attributes_{t:.6f}s.npz"
        np.savez(path, time=np.float64(t), buffering=attributes.buffering, **arrays)
        files.append(str(path))
        summaries.append(_summary(t, attributes.buffering, arrays))
        if table is None and arrays:
            head = [v[:_TABLE_ROWS].reshape(len(v[:_TABLE_ROWS]), -1).astype(np.float64) for v in arrays.values()]
            columns = [c for name, v in arrays.items() for c in _columns(name, v)]
            table = gr.update(value={"headers": columns, "data": np.hstack(head).tolist()}, visible=True,
                              label=f"The first {_TABLE_ROWS} splats at {t:.6f} s")
    return "\n\n".join(summaries), table or gr.update(value=None, visible=False), files


# ── UI ────────────────────────────────────────────────────────────────────────

def main() -> None:
    with gr.Blocks(title="graciasdk") as demo:
        with gr.Row():
            with gr.Column(scale=0, min_width=240):
                scene_file = gr.File(label="Scene (3DGS .ply/.sog or 4DGS)",
                                     file_count="single", type="filepath")
                scene_path = gr.Textbox(label="Or the path of a scene on this computer", placeholder="C:/scenes/scene")
                mode = gr.Radio(["RGB", "Depth", *_FLOW_MODES], value="RGB", label="Mode")
                camera_select = gr.Dropdown(label="Scene camera", choices=[("Bounding box", _BBOX)],
                                            value=_BBOX, visible=False, interactive=True)
                video_time = gr.Slider(0, 1, value=0, step=0.01, label="T", visible=False)
                flow_time = gr.Slider(0, 1, value=0, step=0.01, label="Flow to T", visible=False)
                instance_select = gr.Dropdown(label="Class", choices=[("All classes", 0)],
                                              value=0, visible=False, interactive=True)
                series_toggle = gr.Checkbox(label="Series", value=False, visible=False)
                hands_toggle = gr.Checkbox(label="Hand models", value=False, visible=False)
                hands_mesh = gr.Checkbox(label="Hand mesh", value=False, visible=False)
                data_blob = gr.Dropdown(label="Custom data", choices=[("Values and all blobs", -1)], value=-1, visible=False,
                                        interactive=True)
                with gr.Group(visible=False) as attributes_box:
                    attribute_fields = gr.CheckboxGroup(list(_ATTRIBUTES), value=[f for f in _ATTRIBUTES if f != "sh"],
                                                        label="Attributes")
                    attribute_times = gr.Textbox(label="Times (s)", placeholder="empty: T, or 0.5, 1.25, 2")
                    attribute_button = gr.Button("Read the raw floats")
                gr.Markdown("---")
                colmap_file = gr.File(label="COLMAP (images.bin + cameras.bin)",
                                      file_types=[".bin"], file_count="multiple", type="filepath")
                colmap_status = gr.Textbox(label="Status", interactive=False, max_lines=1)
                colmap_select = gr.Dropdown(label="Camera", choices=[], visible=False, interactive=True)
                cam_info = gr.Textbox(label="Camera params", interactive=False, max_lines=6)
            with gr.Column(scale=1):
                preview = gr.Image(label="Preview", type="numpy", format="png", elem_id="preview")
                data_entries = gr.Markdown(visible=False)
                data_pictures = gr.Gallery(label="Pictures of the custom data", visible=False, columns=4, height="auto")
                attribute_summary = gr.Markdown()
                attribute_table = gr.Dataframe(visible=False, interactive=False)
                attribute_files = gr.File(label="Raw floats, an .npz a time", file_count="multiple")

        inputs = [video_time, mode, colmap_select, instance_select, camera_select, series_toggle, flow_time, hands_toggle,
                  hands_mesh]
        outputs = [preview, cam_info]
        scene_outputs = [video_time, flow_time, instance_select, camera_select, series_toggle, data_blob, attributes_box,
                         hands_toggle, hands_mesh]
        data_outputs = [data_entries, data_pictures]
        scene_file.change(load_scene, scene_file, scene_outputs).then(render, inputs, outputs).then(
            show_custom_data, data_blob, data_outputs)
        scene_path.submit(load_scene, scene_path, scene_outputs).then(render, inputs, outputs).then(
            show_custom_data, data_blob, data_outputs)
        data_blob.input(show_custom_data, data_blob, data_outputs)
        attribute_button.click(read_attributes, [video_time, attribute_times, attribute_fields],
                               [attribute_summary, attribute_table, attribute_files])
        colmap_file.change(load_colmap, colmap_file, [colmap_select, colmap_status]).then(render, inputs, outputs)
        instance_select.change(set_instance, instance_select, None).then(render, inputs, outputs)
        for inp in inputs:
            if inp is not instance_select:
                inp.change(render, inputs, outputs)

    demo.queue(default_concurrency_limit=1)
    host = os.environ.get("GRADIO_SERVER_NAME", "127.0.0.1")
    demo.launch(server_name=host, inbrowser=(host == "127.0.0.1"), css="""
        #preview img { image-rendering: pixelated !important; }
    """)


if __name__ == "__main__":
    main()
