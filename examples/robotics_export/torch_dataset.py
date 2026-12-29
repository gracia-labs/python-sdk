"""Load an exported dataset into PyTorch."""
import json
import sys
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader, Dataset


class GraciaFrames(Dataset):
    def __init__(self, root):
        self.root = Path(root)
        self.meta = json.loads((self.root / "meta.json").read_text())

    def __len__(self):
        return len(self.meta["frames"])

    def __getitem__(self, i):
        info = self.meta["frames"][i]
        with np.load(self.root / info["file"]) as d:
            rgb = torch.from_numpy(d["rgb"]).permute(2, 0, 1).float() / 255
            depth = torch.from_numpy(d["depth"]).unsqueeze(0)
        pose = torch.tensor(self.meta["poses"][info["camera"]], dtype=torch.float32)
        return {"rgb": rgb, "depth": depth, "pose": pose, "time": info["time"]}


if __name__ == "__main__":
    loader = DataLoader(GraciaFrames(sys.argv[1]), batch_size=4, shuffle=True)
    batch = next(iter(loader))
    print({k: tuple(v.shape) for k, v in batch.items()})
