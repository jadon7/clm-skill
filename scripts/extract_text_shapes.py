#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET


NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}


def parse_size(value: str) -> tuple[int, int]:
    try:
        left, right = value.lower().split("x", 1)
        width = int(left)
        height = int(right)
    except Exception as exc:
        raise argparse.ArgumentTypeError(f"Expected WIDTHxHEIGHT, got {value!r}") from exc
    if width <= 0 or height <= 0:
        raise argparse.ArgumentTypeError("Size must be positive")
    return width, height


def shape_text(shape: ET.Element) -> str:
    paragraphs = []
    for paragraph in shape.findall(".//a:p", NS):
        parts = []
        for child in paragraph:
            if child.tag == f"{{{NS['a']}}}r":
                text = child.find("a:t", NS)
                if text is not None and text.text:
                    parts.append(text.text)
            elif child.tag == f"{{{NS['a']}}}br":
                parts.append("\n")
        paragraph_text = "".join(parts).strip()
        if paragraph_text:
            paragraphs.append(paragraph_text)
    return "\n".join(paragraphs).strip()


def extract(pptx: Path, source_size: tuple[int, int], slide_number: int) -> dict:
    with ZipFile(pptx) as archive:
        presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
        slide_size = presentation.find("p:sldSz", NS)
        if slide_size is None:
            raise RuntimeError("Missing p:sldSz in presentation.xml")
        slide_w = int(slide_size.attrib["cx"])
        slide_h = int(slide_size.attrib["cy"])
        slide_xml = f"ppt/slides/slide{slide_number}.xml"
        root = ET.fromstring(archive.read(slide_xml))

    source_w, source_h = source_size
    items = []
    for index, shape in enumerate(root.findall(".//p:sp", NS)):
        text = shape_text(shape)
        if not text:
            continue
        transform = shape.find(".//a:xfrm", NS)
        if transform is None:
            continue
        offset = transform.find("a:off", NS)
        extent = transform.find("a:ext", NS)
        if offset is None or extent is None:
            continue
        x = int(offset.attrib.get("x", "0"))
        y = int(offset.attrib.get("y", "0"))
        w = int(extent.attrib.get("cx", "0"))
        h = int(extent.attrib.get("cy", "0"))
        items.append(
            {
                "index": index,
                "text": text,
                "px": {
                    "x": x / slide_w * source_w,
                    "y": y / slide_h * source_h,
                    "w": w / slide_w * source_w,
                    "h": h / slide_h * source_h,
                },
                "emu": {"x": x, "y": y, "w": w, "h": h},
            }
        )

    return {
        "pptx": str(pptx),
        "slideNumber": slide_number,
        "sourceSize": {"width": source_w, "height": source_h},
        "slideSizeEmu": {"width": slide_w, "height": slide_h},
        "items": items,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract text boxes and source-pixel coordinates from a text-only PPTX.")
    parser.add_argument("--pptx", required=True)
    parser.add_argument("--source-size", required=True, type=parse_size)
    parser.add_argument("--slide", type=int, default=1)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    data = extract(Path(args.pptx), args.source_size, args.slide)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "count": len(data["items"]), "out": str(out)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
