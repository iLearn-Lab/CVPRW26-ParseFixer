# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple

from PIL import Image

from .block_utils import extract_bbox


def crop_block_image(image_path: Path, block: dict, out_path: Path, padding: int = 8) -> Optional[Path]:
    bbox = extract_bbox(block)
    if bbox is None:
        return None
    image_path = Path(image_path)
    out_path = Path(out_path)
    with Image.open(image_path).convert("RGB") as im:
        w, h = im.size
        x1, y1, x2, y2 = bbox

        # MinerU2.5 Pro 2604 returns normalized bbox coordinates such as
        # [0.043, 0.427, 0.889, 0.851]. If all coordinates look normalized,
        # convert them to pixel coordinates before applying padding.
        if max(abs(x1), abs(y1), abs(x2), abs(y2)) <= 1.5:
            x1, x2 = x1 * w, x2 * w
            y1, y2 = y1 * h, y2 * h

        x1 = int(max(0, round(x1) - padding))
        y1 = int(max(0, round(y1) - padding))
        x2 = int(min(w, round(x2) + padding))
        y2 = int(min(h, round(y2) + padding))
        if x2 <= x1 or y2 <= y1:
            return None
        crop = im.crop((x1, y1, x2, y2))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        crop.save(out_path)
        return out_path
