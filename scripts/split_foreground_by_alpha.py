#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


ROOT = Path(__file__).resolve().parents[1]


def parse_hex_color(value: str) -> tuple[int, int, int]:
    text = value.strip().lstrip("#")
    if len(text) != 6:
        raise ValueError(f"Expected #rrggbb color, got {value!r}")
    return tuple(int(text[i : i + 2], 16) for i in (0, 2, 4))


def chroma_key_to_rgba(
    rgb_image: Image.Image,
    key: tuple[int, int, int],
    threshold: int,
    soft_range: int,
    remove_pink_fringe: bool,
) -> Image.Image:
    rgb = np.asarray(rgb_image.convert("RGB"), dtype=np.int16)
    key_arr = np.array(key, dtype=np.int16)
    dist = np.abs(rgb - key_arr).sum(axis=2)

    alpha = np.full(dist.shape, 255, dtype=np.uint8)
    alpha[dist <= threshold] = 0

    if soft_range > 0:
        soft = (dist > threshold) & (dist <= threshold + soft_range)
        alpha[soft] = np.clip(((dist[soft] - threshold) / soft_range) * 255, 0, 255).astype(np.uint8)

    if remove_pink_fringe:
        r = rgb[:, :, 0]
        g = rgb[:, :, 1]
        b = rgb[:, :, 2]
        fringe = (r > 145) & (b > 145) & (g < 155) & (np.abs(r - b) < 90)
        alpha[fringe] = 0

    # Default to a clean binary matte. Soft alpha looks nicer on perfect masks,
    # but generated chroma-key grids often contain faint key-color haze that
    # becomes dirty residue in PPT after compositing.
    if soft_range <= 0:
        alpha = np.where(alpha > 0, 255, 0).astype(np.uint8)

    rgba = np.dstack([rgb.astype(np.uint8), alpha])
    return Image.fromarray(rgba, "RGBA")


class UnionFind:
    def __init__(self) -> None:
        self.parent = [0]

    def make(self) -> int:
        label = len(self.parent)
        self.parent.append(label)
        return label

    def find(self, value: int) -> int:
        parent = self.parent
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        if left_root < right_root:
            self.parent[right_root] = left_root
        else:
            self.parent[left_root] = right_root


def connected_components(mask: np.ndarray) -> tuple[np.ndarray, list[dict]]:
    h, w = mask.shape
    labels = np.zeros((h, w), dtype=np.int32)
    uf = UnionFind()

    for y in range(h):
        row = labels[y]
        prev = labels[y - 1] if y > 0 else None
        xs = np.flatnonzero(mask[y])
        for x in xs:
            neighbors = []
            if x > 0 and row[x - 1]:
                neighbors.append(int(row[x - 1]))
            if prev is not None:
                if prev[x]:
                    neighbors.append(int(prev[x]))
                if x > 0 and prev[x - 1]:
                    neighbors.append(int(prev[x - 1]))
                if x + 1 < w and prev[x + 1]:
                    neighbors.append(int(prev[x + 1]))
            if not neighbors:
                row[x] = uf.make()
                continue
            label = min(neighbors)
            row[x] = label
            for neighbor in neighbors:
                uf.union(label, neighbor)

    remap: dict[int, int] = {}
    next_label = 1
    ys, xs = np.nonzero(labels)
    for y, x in zip(ys, xs, strict=False):
        root = uf.find(int(labels[y, x]))
        mapped = remap.get(root)
        if mapped is None:
            mapped = next_label
            remap[root] = mapped
            next_label += 1
        labels[y, x] = mapped

    count = next_label - 1
    if count == 0:
        return labels, []

    ys, xs = np.nonzero(labels)
    vals = labels[ys, xs]
    areas = np.bincount(vals, minlength=count + 1)
    sum_x = np.bincount(vals, weights=xs, minlength=count + 1)
    sum_y = np.bincount(vals, weights=ys, minlength=count + 1)

    min_x = np.full(count + 1, w, dtype=np.int32)
    min_y = np.full(count + 1, h, dtype=np.int32)
    max_x = np.zeros(count + 1, dtype=np.int32)
    max_y = np.zeros(count + 1, dtype=np.int32)
    np.minimum.at(min_x, vals, xs)
    np.minimum.at(min_y, vals, ys)
    np.maximum.at(max_x, vals, xs)
    np.maximum.at(max_y, vals, ys)

    components = []
    for label in range(1, count + 1):
        area = int(areas[label])
        if area == 0:
            continue
        components.append(
            {
                "label": label,
                "area": area,
                "bbox": [int(min_x[label]), int(min_y[label]), int(max_x[label]) + 1, int(max_y[label]) + 1],
                "centroid": [float(sum_x[label] / area), float(sum_y[label] / area)],
            }
        )
    return labels, components


def build_mask(rgba: Image.Image, alpha_threshold: int, close_radius: int) -> np.ndarray:
    alpha = rgba.getchannel("A")
    mask = alpha.point(lambda value: 255 if value >= alpha_threshold else 0)
    if close_radius > 0:
        size = close_radius * 2 + 1
        mask = mask.filter(ImageFilter.MaxFilter(size)).filter(ImageFilter.MinFilter(size))
    return np.asarray(mask, dtype=np.uint8) > 0


def draw_debug(
    image_size: tuple[int, int],
    components: list[dict],
    assignments: dict[str, list[int]],
    elements: list[dict],
    output: Path,
) -> None:
    debug = Image.new("RGB", image_size, "#f5fbff")
    draw = ImageDraw.Draw(debug)
    label_to_component = {component["label"]: component for component in components}
    colors = ["#0f65d8", "#1aa35a", "#d97706", "#9333ea", "#0f766e", "#be123c"]
    for index, element in enumerate(elements):
        color = colors[index % len(colors)]
        labels = assignments.get(element["id"], [])
        for label in labels:
            component = label_to_component[label]
            x1, y1, x2, y2 = component["bbox"]
            draw.rectangle((x1, y1, x2, y2), outline=color, width=3)
        if labels:
            boxes = [label_to_component[label]["bbox"] for label in labels]
            x1 = min(box[0] for box in boxes)
            y1 = min(box[1] for box in boxes)
            x2 = max(box[2] for box in boxes)
            y2 = max(box[3] for box in boxes)
            draw.text((x1 + 4, y1 + 4), f"{index + 1:02d} {element['id']}", fill=color)
    output.parent.mkdir(parents=True, exist_ok=True)
    debug.save(output)


def make_contact_sheet(paths: list[Path], output: Path) -> None:
    thumb_w = 180
    thumb_h = 150
    cols = 4
    rows = (len(paths) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * thumb_w, rows * thumb_h), "#f5fbff")
    draw = ImageDraw.Draw(sheet)
    for index, path in enumerate(paths):
        im = Image.open(path).convert("RGBA")
        im.thumbnail((thumb_w - 30, thumb_h - 38), Image.Resampling.LANCZOS)
        x = (index % cols) * thumb_w + (thumb_w - im.width) // 2
        y = (index // cols) * thumb_h + 14
        bg = Image.new("RGBA", im.size, "#f5fbff")
        bg.alpha_composite(im)
        sheet.paste(bg.convert("RGB"), (x, y))
        draw.text(((index % cols) * thumb_w + 8, (index // cols) * thumb_h + thumb_h - 20), path.stem, fill="#143a7b")
    output.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output, quality=94)


def main() -> None:
    parser = argparse.ArgumentParser(description="Split a chroma-key foreground grid by alpha connected components.")
    parser.add_argument("--image", default=str(ROOT / "assets" / "foreground-grid-image2.png"))
    parser.add_argument("--plan", default=str(ROOT / "layout" / "foreground-grid-plan.json"))
    parser.add_argument("--out-dir", default=str(ROOT / "assets" / "foreground-alpha-components"))
    parser.add_argument("--key", default="#ff00ff")
    parser.add_argument("--key-threshold", type=int, default=110)
    parser.add_argument("--soft-range", type=int, default=0)
    parser.add_argument("--alpha-threshold", type=int, default=128)
    parser.add_argument("--min-area", type=int, default=24)
    parser.add_argument("--pad", type=int, default=18)
    parser.add_argument("--close-radius", type=int, default=0)
    parser.add_argument("--keep-pink-fringe", action="store_true")
    args = parser.parse_args()

    image_path = Path(args.image)
    plan_path = Path(args.plan)
    out_dir = Path(args.out_dir)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    source = Image.open(image_path).convert("RGB")
    key = parse_hex_color(args.key)
    rgba = chroma_key_to_rgba(source, key, args.key_threshold, args.soft_range, not args.keep_pink_fringe)
    mask = build_mask(rgba, args.alpha_threshold, args.close_radius)
    labels, components = connected_components(mask)
    components = [component for component in components if component["area"] >= args.min_area]

    cols = plan["grid"]["cols"]
    rows = plan["grid"]["rows"]
    cell_w = source.width / cols
    cell_h = source.height / rows
    element_by_cell = {tuple(element["cell"]): element for element in plan["elements"]}
    assignments: dict[str, list[int]] = {element["id"]: [] for element in plan["elements"]}

    for component in components:
        cx, cy = component["centroid"]
        col = min(cols - 1, max(0, int(cx // cell_w)))
        row = min(rows - 1, max(0, int(cy // cell_h)))
        element = element_by_cell.get((col, row))
        if element is None:
            continue
        assignments[element["id"]].append(component["label"])

    out_dir.mkdir(parents=True, exist_ok=True)
    output_paths: list[Path] = []
    manifest = []
    label_to_component = {component["label"]: component for component in components}
    rgba_arr = np.asarray(rgba).copy()

    for index, element in enumerate(plan["elements"], start=1):
        assigned_labels = assignments[element["id"]]
        if not assigned_labels:
            manifest.append({"index": index, "id": element["id"], "error": "no components assigned"})
            continue
        boxes = [label_to_component[label]["bbox"] for label in assigned_labels]
        x1 = max(0, min(box[0] for box in boxes) - args.pad)
        y1 = max(0, min(box[1] for box in boxes) - args.pad)
        x2 = min(source.width, max(box[2] for box in boxes) + args.pad)
        y2 = min(source.height, max(box[3] for box in boxes) + args.pad)

        crop = rgba_arr[y1:y2, x1:x2, :].copy()
        keep = np.isin(labels[y1:y2, x1:x2], assigned_labels)
        crop[:, :, 3] = np.where(keep, 255, 0).astype(np.uint8)
        out = out_dir / f"item{index:02d}.png"
        Image.fromarray(crop, "RGBA").save(out)
        output_paths.append(out)
        manifest.append(
            {
                "index": index,
                "id": element["id"],
                "cell": element["cell"],
                "componentLabels": assigned_labels,
                "componentCount": len(assigned_labels),
                "bbox": [x1, y1, x2, y2],
                "output": str(out),
                "size": [x2 - x1, y2 - y1],
                "alphaPixels": int(keep.sum()),
            }
        )

    (out_dir / "split-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    make_contact_sheet(output_paths, out_dir / "contact-sheet.jpg")
    draw_debug(source.size, components, assignments, plan["elements"], out_dir / "debug-components.png")
    rgba.save(out_dir / "debug-alpha-source.png")

    missing = [item for item in manifest if item.get("error")]
    print(
        json.dumps(
            {
                "ok": not missing,
                "source": str(image_path),
                "outDir": str(out_dir),
                "componentCount": len(components),
                "elementCount": len(output_paths),
                "missing": missing,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
