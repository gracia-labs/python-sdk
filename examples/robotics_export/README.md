# Robotics data export

Export color, depth and camera poses from a Gracia scene, then load them in PyTorch.

Virtual cameras circle the scene. For every second of a clip, each camera saves one RGB image and one depth map.

## Files

| File | What it does |
| --- | --- |
| `export_dataset.py` | Renders the views and writes `.npz` files plus `meta.json` |
| `check_alignment.py` | Projects one view into the next to compare depth |
| `make_demo.py` | Makes a color and depth GIF |
| `run.py` | Runs the three steps above with one command |
| `torch_dataset.py` | PyTorch `Dataset` for the exported files (needs `torch`) |

## Requirements

Linux x64, Python 3.12 or newer, a GPU with a working Vulkan driver, `graciasdk` and `pillow`.

From the repository root:

```bash
pip install --find-links wheels graciasdk pillow
```

## Run

```bash
python examples/robotics_export/run.py path/to/scene.mint
python examples/robotics_export/torch_dataset.py data
```

`run.py` exports 36 cameras at 1 frame per second, 256 by 256 pixels, into `data/`. For other settings, run `export_dataset.py` directly (see `--help`).

## Output

* `tNNNNN_cNN.npz`: `rgb` (uint8) and `depth` (float32), for each time and camera
* `meta.json`: intrinsics, camera to world poses and the frame list
* Depth is positive view space Z in scene units. 0 means no hit.

## Headless setup on a Kaggle T4

Kaggle's T4 image had no Vulkan driver configured, and `GraciaSDK()` crashed with a segmentation fault. These notebook cells fixed it on driver 580.178.04. The package version must match your driver (`nvidia-smi`).

```
%cd /kaggle/working
!apt-get update -qq
!apt-get install -y -qq vulkan-tools libvulkan1 libx11-6 libxext6 libegl1 libglvnd0
!apt-get download libnvidia-gl-580=580.178.04-1ubuntu1 libnvidia-gpucomp-580=580.178.04-1ubuntu1
!for f in libnvidia-*.deb; do dpkg-deb -x "$f" nv; done
!sed 's/libGLX_nvidia.so.0/libEGL_nvidia.so.0/' nv/usr/share/vulkan/icd.d/nvidia_icd.json > nvidia_egl_icd.json
%env VK_ICD_FILENAMES=/kaggle/working/nvidia_egl_icd.json
%env LD_LIBRARY_PATH=/kaggle/working/nv/usr/lib/x86_64-linux-gnu:/usr/local/nvidia/lib64
!vulkaninfo --summary
```

Kaggle's Python may be older than 3.12, so use a separate environment:

```
!git clone https://github.com/gracia-labs/python-sdk
!pip install -q uv
!uv venv --python 3.12 venv
!uv pip install --python venv/bin/python --find-links python-sdk/wheels graciasdk pillow
```

## Tested

One 16.9 second `.mint` clip on a Kaggle T4: 612 frames. Alignment between two neighbouring cameras at the first second: 3679 points, median relative depth error 0.25%, 87.7% within 5%.

## Limits

* The exporter plays the clip forward at 30 steps per second, because large `set_time` jumps returned an unchanged frame in our tests.
* The camera ring is framed on the first bounding box and assumes Y is up.
* The alignment check does not show that depth is in metres.
* Still scenes (`.ply`, `.sog`), other GPUs and Docker are untested.
* The data has no robot actions, so it cannot train a robot policy on its own.
