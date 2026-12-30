#!/usr/bin/env python3
"""Offline fixed-script renderer for `handwritten-column-diary` (a13 · 在碎片生活里埋藏不芽的甜).

Generates an 810x1080 (3:4) @ 30fps H.264 MP4 horizontal-sliding photo diary:
  - Full-bleed vertical photos with gentle Ken Burns drift and quintic horizontal slide transitions
    during the last 12 frames of each page (default 80 frames / 2.67s per page).
  - Vibrant tilted vertical handwritten English column (Schoolbell / IndieFlower, 2x supersampled)
    cycling vivid editorial marker colors with crisp readability shadow.
  - Delicate two-line Chinese/English subtitle anchored cleanly at the bottom over a soft dark veil.
  - Graceful 1..N multi-photo support (auto-cycles with varied crop focus when fewer photos than pages).
  - Clean audio policy: uses explicit `bgm_path` or bundled `assets/reference.m4a` when present,
    otherwise outputs clean silent MP4 (`-an`), never synthesized beeps/pads.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

try:
    import cv2  # type: ignore
except Exception:
    cv2 = None

CANVAS_W = 810
CANVAS_H = 1080
FPS = 30
DEFAULT_FRAMES_PER_PAGE = 80
DEFAULT_SLIDE_FRAMES = 12
MAX_DEFAULT_PAGES = 11

SKILL_ROOT = Path(__file__).resolve().parent.parent
FONTS_DIR = SKILL_ROOT / "assets" / "fonts"
FONT_SCHOOLBELL = FONTS_DIR / "Schoolbell-Regular.ttf"
FONT_INDIE = FONTS_DIR / "IndieFlower-Regular.ttf"
FONT_NOTO_SC = FONTS_DIR / "NotoSansSC-Bold.ttf"

# Faithful vivid marker palette inspired by a13 reference strip
DEFAULT_COLORS = [
    "#fff078",  # vivid lemon yellow
    "#3b62ff",  # electric cobalt blue
    "#ffb280",  # warm tangerine peach
    "#ff6b9d",  # bright rose pink
    "#29ff82",  # vivid mint green
    "#a5bdff",  # soft periwinkle sky
    "#ffe815",  # sunflower yellow
    "#ff9ec6",  # cotton candy rose
    "#5ce1e6",  # bright cyan aqua
    "#ff9e64",  # warm coral apricot
    "#b8f28c",  # fresh lime mint
]

# Editorial tilted column angles (degrees, PIL CCW positive) & anchor placements
DEFAULT_ANGLES = [-9.0, 10.5, -3.5, 8.5, -10.0, -7.0, 9.0, -8.5, 6.0, -9.5, 7.5]
DEFAULT_ANCHORS = [
    (0.55, 0.44),
    (0.62, 0.45),
    (0.50, 0.43),
    (0.55, 0.41),
    (0.52, 0.43),
    (0.47, 0.42),
    (0.57, 0.44),
    (0.46, 0.45),
    (0.54, 0.43),
    (0.48, 0.44),
    (0.52, 0.44),
]

VARIED_FOCUSES = [
    (0.50, 0.46),
    (0.42, 0.40),
    (0.58, 0.48),
    (0.48, 0.35),
    (0.55, 0.56),
    (0.40, 0.52),
    (0.60, 0.38),
    (0.50, 0.58),
    (0.45, 0.44),
    (0.56, 0.42),
    (0.47, 0.50),
]

DEFAULT_ENTRIES = [
    "QUIET / LIGHT / KEPT / INSIDE / THIS / FRAME|把此刻的微光|悄悄收进相册里",
    "SMALL / MOMENTS / WORTH / HOLDING / ONTO|日常里的微小瞬间|都值得慢慢回味",
    "WALKING / SLOWLY / THROUGH / THE / DAY|把脚步放慢一点|听见生活的呼吸",
    "SOFT / COLORS / IN / ORDINARY / HOURS|寻常日子里的色彩|藏着温柔的甜",
    "KEEPING / THIS / VIEW / FOR / LATER|留住眼前的风景|留给之后的自己",
    "EVERY / CORNER / HOLDS / A / STORY|走过的每一个角落|都留下一句注脚",
    "STILL / AIR / AND / A / CALM / HEART|安静下来的时候|世界也变得柔软",
    "SAVING / ALL / THE / LITTLE / SPARKS|收集细碎的闪光|拼成完整的日记",
    "HERE / IS / WHERE / TIME / PAUSED|时间在这里停顿|只剩下此刻刚好",
    "GENTLE / DAYS / WRITTEN / IN / LIGHT|被光影写下的日子|每一页都有温度",
    "SWEET / FRAGMENTS / OF / OUR / LIFE|在碎片生活里|埋藏不芽的甜",
]


class RenderError(Exception):
    def __init__(self, code: str, message: str, remedy: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.remedy = remedy
        self.details = details or {}


def emit_json(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def parse_hex_color(value: Any, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    if not isinstance(value, str):
        return fallback
    s = value.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return fallback
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return fallback


def contains_cjk(text: str) -> bool:
    for ch in text:
        cp = ord(ch)
        if (
            0x4E00 <= cp <= 0x9FFF
            or 0x3400 <= cp <= 0x4DBF
            or 0x3000 <= cp <= 0x303F
            or 0xFF00 <= cp <= 0xFFEF
        ):
            return True
    return False


def resolve_input_path(raw: str, field: str) -> Path:
    if not raw or not isinstance(raw, str):
        raise RenderError("MISSING_INPUT", f"Missing path for '{field}'.", f"Provide a valid relative path for '{field}'.")
    if "://" in raw:
        raise RenderError("REMOTE_URL_FORBIDDEN", f"Remote URL forbidden for '{field}'.", "Upload local file to sandbox workspace.")
    p = Path(raw)
    if not p.is_file():
        raise RenderError("FILE_NOT_FOUND", f"File not found: {raw}", "Upload the file to workspace and verify relative path.", {"field": field, "path": raw})
    return p


def load_font(path: Path, size: int) -> tuple[ImageFont.FreeTypeFont, bool]:
    if path.is_file():
        try:
            return ImageFont.truetype(str(path), max(10, int(size))), True
        except OSError:
            pass
    for fallback in (FONT_SCHOOLBELL, FONT_INDIE, FONT_NOTO_SC):
        if fallback.is_file():
            try:
                return ImageFont.truetype(str(fallback), max(10, int(size))), True
            except OSError:
                continue
    return ImageFont.load_default(), False


def cover_crop_image(img: Image.Image, target_w: int, target_h: int, focus: tuple[float, float]) -> Image.Image:
    src_w, src_h = img.size
    src_ar = src_w / max(1, src_h)
    dst_ar = target_w / max(1, target_h)
    fx = float(np.clip(focus[0], 0.0, 1.0))
    fy = float(np.clip(focus[1], 0.0, 1.0))
    if src_ar > dst_ar:
        crop_h = src_h
        crop_w = max(1, int(round(src_h * dst_ar)))
        cx = int(round(fx * src_w))
        x0 = max(0, min(src_w - crop_w, cx - crop_w // 2))
        y0 = 0
    else:
        crop_w = src_w
        crop_h = max(1, int(round(src_w / dst_ar)))
        cy = int(round(fy * src_h))
        y0 = max(0, min(src_h - crop_h, cy - crop_h // 2))
        x0 = 0
    cropped = img.crop((x0, y0, x0 + crop_w, y0 + crop_h))
    return cropped.resize((target_w, target_h), Image.Resampling.LANCZOS)


def polish_photo(img: Image.Image) -> Image.Image:
    """Subtle clean editorial contrast/color polish without distorting original tones."""
    img = ImageEnhance.Contrast(img).enhance(1.04)
    img = ImageEnhance.Color(img).enhance(1.05)
    return img


def wrap_vertical_column(text: str, max_chars_per_line: int = 10) -> list[str]:
    """Wrap English phrase into tall narrow editorial diary column (4-8 lines)."""
    raw = text.strip()
    if not raw:
        return ["QUIET", "MOMENT"]
    # Explicit line breaks via '/' or '\n'
    if "\n" in raw:
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        return [ln.upper() if not contains_cjk(ln) else ln for ln in lines[:10]]
    if "/" in raw:
        lines = [ln.strip() for ln in raw.split("/") if ln.strip()]
        return [ln.upper() if not contains_cjk(ln) else ln for ln in lines[:10]]

    if contains_cjk(raw):
        chunk = max(2, min(5, int(math.ceil(len(raw) / 5.0))))
        return [raw[i : i + chunk] for i in range(0, len(raw), chunk)][:8]

    words = raw.upper().split()
    lines: list[str] = []
    cur = ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= max_chars_per_line:
            cur = cur + " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    # If too few lines (e.g. 2-3 words), split 1 word per line for tall vertical look
    if len(lines) <= 3 and len(words) >= 4:
        lines = words[:9]
    return lines[:9]


def parse_entry(raw_item: Any, idx: int) -> dict[str, Any]:
    default_color = DEFAULT_COLORS[idx % len(DEFAULT_COLORS)]
    default_angle = DEFAULT_ANGLES[idx % len(DEFAULT_ANGLES)]
    default_anchor = DEFAULT_ANCHORS[idx % len(DEFAULT_ANCHORS)]

    if isinstance(raw_item, dict):
        en = str(raw_item.get("en", raw_item.get("title", raw_item.get("column", "")))).strip()
        line1 = str(raw_item.get("line1", raw_item.get("sub1", raw_item.get("cn1", "")))).strip()
        line2 = str(raw_item.get("line2", raw_item.get("sub2", raw_item.get("cn2", "")))).strip()
        if not en and isinstance(raw_item.get("text"), str):
            parts = [p.strip() for p in raw_item["text"].split("|")]
            en = parts[0] if len(parts) >= 1 else ""
            line1 = line1 or (parts[1] if len(parts) >= 2 else "")
            line2 = line2 or (parts[2] if len(parts) >= 3 else "")
        color = str(raw_item.get("color", default_color))
        angle = float(raw_item.get("angle", default_angle))
        x = float(raw_item.get("x", default_anchor[0]))
        y = float(raw_item.get("y", default_anchor[1]))
        return {
            "en": en or "SWEET MOMENTS",
            "line1": line1,
            "line2": line2,
            "color": color,
            "angle": float(np.clip(angle, -24.0, 24.0)),
            "x": float(np.clip(x, 0.24, 0.78)),
            "y": float(np.clip(y, 0.24, 0.66)),
        }

    s = str(raw_item).strip()
    parts = [p.strip() for p in s.split("|")]
    en = parts[0] if len(parts) >= 1 and parts[0] else "SWEET MOMENTS"
    line1 = parts[1] if len(parts) >= 2 else ""
    line2 = parts[2] if len(parts) >= 3 else ""
    return {
        "en": en,
        "line1": line1,
        "line2": line2,
        "color": default_color,
        "angle": default_angle,
        "x": default_anchor[0],
        "y": default_anchor[1],
    }


def brighten_for_subtitle(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """Lift dark/saturated marker colors (like cobalt blue) slightly so small bottom subtitles stay crisp."""
    r, g, b = rgb
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    mix = 0.48 if luma < 145 else 0.22
    nr = int(round(r * (1.0 - mix) + 255 * mix))
    ng = int(round(g * (1.0 - mix) + 252 * mix))
    nb = int(round(b * (1.0 - mix) + 245 * mix))
    return (nr, ng, nb)


def render_page_overlay(
    entry: dict[str, Any],
    page_idx: int,
    total_pages: int,
    font_style: str,
    w: int,
    h: int,
) -> tuple[np.ndarray, bool]:
    """Pre-render static RGBA graphic overlay for a page (tilted column + bottom veil + subtitle)."""
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    all_ok = True

    # 1. Subtle bottom gradient veil so delicate 2-line subtitle is always clean & legible
    veil_h = int(round(h * 0.22))
    ys = np.linspace(0.0, 1.0, veil_h, dtype=np.float32)
    alpha_curve = (ys ** 1.75) * 0.46
    veil_rgba = np.zeros((veil_h, w, 4), dtype=np.uint8)
    veil_rgba[..., 0] = 8
    veil_rgba[..., 1] = 10
    veil_rgba[..., 2] = 14
    veil_rgba[..., 3] = np.clip(np.rint(alpha_curve[:, None] * 255.0), 0, 255).astype(np.uint8)
    overlay.alpha_composite(Image.fromarray(veil_rgba, mode="RGBA"), dest=(0, h - veil_h))

    # 2. Tilted vertical handwritten English column (2x supersampled, sleek narrow a13 proportions)
    accent_rgb = parse_hex_color(entry["color"], (255, 240, 120))
    lines = wrap_vertical_column(entry["en"], max_chars_per_line=9)
    has_cjk_col = any(contains_cjk(ln) for ln in lines)

    ss = 2
    col_font_path = FONT_NOTO_SC if has_cjk_col else (FONT_INDIE if font_style == "indie" else FONT_SCHOOLBELL)
    # Sleek, tall, narrow editorial proportions matching a13 reference strip
    base_fs = 52 if len(lines) <= 5 else (48 if len(lines) <= 7 else 44)
    longest_len = max((len(ln) for ln in lines), default=6)
    if longest_len >= 10:
        base_fs = int(round(base_fs * 0.84))
    elif longest_len >= 8:
        base_fs = int(round(base_fs * 0.92))
    font_hi, ok1 = load_font(col_font_path, base_fs * ss)
    all_ok = all_ok and ok1

    tmp_img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    tmp_draw = ImageDraw.Draw(tmp_img)
    line_metrics: list[tuple[str, int, int, int, int]] = []
    max_lw = 0
    total_lh = 0
    line_gap = int(round(base_fs * 0.14 * ss))
    for ln in lines:
        bb = tmp_draw.textbbox((0, 0), ln, font=font_hi, stroke_width=2)
        lw = bb[2] - bb[0]
        lh = bb[3] - bb[1]
        line_metrics.append((ln, lw, lh, bb[0], bb[1]))
        max_lw = max(max_lw, lw)
        total_lh += lh + line_gap
    total_lh = max(1, total_lh - line_gap)

    # Extra generous canvas padding so jitter + shadow + stroke never clip inside box
    pad = 64 * ss
    box_w = max_lw + pad * 2
    box_h = total_lh + pad * 2

    sh_layer = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    sh_draw = ImageDraw.Draw(sh_layer)
    fg_layer = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    fg_draw = ImageDraw.Draw(fg_layer)

    cur_y = pad
    for li, (ln, lw, lh, bx0, by0) in enumerate(line_metrics):
        jitter_x = int(round(math.sin((page_idx + 1) * 1.9 + li * 1.35) * 7.0 * ss))
        lx = int(round((box_w - lw) * 0.5)) - bx0 + jitter_x
        ly = cur_y - by0
        sh_draw.text((lx + 3 * ss, ly + 4 * ss), ln, font=font_hi, fill=(8, 10, 16, 170), stroke_width=2 * ss, stroke_fill=(8, 10, 16, 135))
        fg_draw.text((lx, ly), ln, font=font_hi, fill=(*accent_rgb, 252), stroke_width=max(1, int(0.9 * ss)), stroke_fill=(*accent_rgb, 252))
        cur_y += lh + line_gap

    sh_blur = sh_layer.filter(ImageFilter.GaussianBlur(radius=3.5 * ss))
    col_hi = Image.alpha_composite(sh_blur, fg_layer)

    # Rotate cleanly, crop to tight ink bbox, and guarantee safe max width (<= 52% of frame)
    angle = entry["angle"]
    col_rot_hi = col_hi.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    tight_bb = col_rot_hi.getbbox()
    if tight_bb is not None:
        col_rot_hi = col_rot_hi.crop(tight_bb)

    lo_w = max(1, int(round(col_rot_hi.width / ss)))
    lo_h = max(1, int(round(col_rot_hi.height / ss)))
    max_allowed_w = int(round(w * 0.52))
    max_allowed_h = int(round(h * 0.62))
    fit_scale = min(1.0, max_allowed_w / max(1, lo_w), max_allowed_h / max(1, lo_h))
    lo_w = max(1, int(round(lo_w * fit_scale)))
    lo_h = max(1, int(round(lo_h * fit_scale)))
    col_lo = col_rot_hi.resize((lo_w, lo_h), Image.Resampling.LANCZOS)

    # Clamp placement strictly inside safe margins so zero letters ever clip at frame borders
    anchor_x = int(round(w * entry["x"]))
    anchor_y = int(round(h * entry["y"]))
    px = int(round(anchor_x - col_lo.width * 0.5))
    py = int(round(anchor_y - col_lo.height * 0.5))
    margin_x = 36
    margin_top = 56
    margin_bot = h - 170
    px = max(margin_x, min(w - col_lo.width - margin_x, px))
    py = max(margin_top, min(margin_bot - col_lo.height, py))
    overlay.alpha_composite(col_lo, dest=(px, py))

    # 3. Delicate two-line bottom subtitle (Chinese/English)
    sub_lines = [s for s in (entry.get("line1", ""), entry.get("line2", "")) if s]
    if sub_lines:
        sub_rgb = brighten_for_subtitle(accent_rgb)
        sub_fs = 23
        sub_font, ok2 = load_font(FONT_NOTO_SC, sub_fs)
        all_ok = all_ok and ok2

        sub_layer = Image.new("RGBA", (w, 160), (0, 0, 0, 0))
        sub_sh = Image.new("RGBA", (w, 160), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sub_layer)
        shd = ImageDraw.Draw(sub_sh)

        # Position centered or gently offset horizontally for editorial variety (like a13)
        sub_y0 = 56 if len(sub_lines) == 1 else 36
        for si, sln in enumerate(sub_lines[:2]):
            bb = sd.textbbox((0, 0), sln, font=sub_font)
            sw = bb[2] - bb[0]
            sx = int(round((w - sw) * 0.5)) - bb[0]
            sy = sub_y0 + si * 34 - bb[1]
            shd.text((sx + 1, sy + 2), sln, font=sub_font, fill=(6, 8, 12, 195), stroke_width=2, stroke_fill=(6, 8, 12, 165))
            sd.text((sx, sy), sln, font=sub_font, fill=(*sub_rgb, 248))
        sub_comp = Image.alpha_composite(sub_sh.filter(ImageFilter.GaussianBlur(radius=2.2)), sub_layer)
        overlay.alpha_composite(sub_comp, dest=(0, h - 148))

    # 4. Ultra-subtle minimalist editorial page index at top margin (like a13 film micro-header)
    micro_font, _ = load_font(FONT_NOTO_SC, 14)
    idx_label = f"{page_idx + 1:02d} / {total_pages:02d}"
    md = ImageDraw.Draw(overlay)
    md.text((34, 24), idx_label, font=micro_font, fill=(255, 255, 255, 138))

    return np.asarray(overlay, dtype=np.float32) / 255.0, all_ok


def quintic_ease_in_out(t: float) -> float:
    t = float(np.clip(t, 0.0, 1.0))
    if t < 0.5:
        return 16.0 * (t ** 5)
    return 1.0 - ((-2.0 * t + 2.0) ** 5) / 2.0


def sample_ken_burns(photo_rgb: Image.Image, prog: float, zoom_amount: float = 0.032, pan_dir: int = 1) -> np.ndarray:
    """Fast subtle Ken Burns push-in on an oversampled (1.06x) base photo."""
    ow, oh = photo_rgb.size
    scale = 1.0 + zoom_amount * prog
    crop_w = CANVAS_W / scale
    crop_h = CANVAS_H / scale
    # Map into oversampled base dimensions
    base_scale = ow / CANVAS_W
    cw = crop_w * base_scale
    ch = crop_h * base_scale
    dx = (ow - cw) * 0.5 + pan_dir * (prog - 0.5) * 10.0
    dy = (oh - ch) * 0.5 - (prog - 0.5) * 6.0
    x0 = float(np.clip(dx, 0.0, max(0.0, ow - cw)))
    y0 = float(np.clip(dy, 0.0, max(0.0, oh - ch)))
    cropped = photo_rgb.crop((x0, y0, x0 + cw, y0 + ch)).resize((CANVAS_W, CANVAS_H), Image.Resampling.BILINEAR)
    return np.asarray(cropped, dtype=np.float32) / 255.0


def composite_page_frame(photo_f: np.ndarray, overlay_f: np.ndarray) -> np.ndarray:
    a = overlay_f[..., 3:4]
    out = overlay_f[..., :3] * a + photo_f * (1.0 - a)
    return np.clip(np.rint(out * 255.0), 0, 255).astype(np.uint8)


def slide_horizontal(curr_u8: np.ndarray, next_u8: np.ndarray, u: float) -> np.ndarray:
    """Quintic horizontal page slide with subtle editorial seam shadow."""
    e = quintic_ease_in_out(u)
    shift = int(round(e * CANVAS_W))
    if shift <= 0:
        return curr_u8
    if shift >= CANVAS_W:
        return next_u8
    out = np.empty_like(curr_u8)
    split_x = CANVAS_W - shift
    out[:, :split_x] = curr_u8[:, shift:]
    out[:, split_x:] = next_u8[:, :shift]

    # Delicate vertical seam gradient shadow along the leading edge of the incoming page
    sw = min(22, split_x)
    if sw > 2:
        grad = np.linspace(0.0, 0.34, sw, dtype=np.float32)[None, :, None]
        region = out[:, split_x - sw : split_x].astype(np.float32)
        out[:, split_x - sw : split_x] = np.clip(np.rint(region * (1.0 - grad)), 0, 255).astype(np.uint8)
    return out


def make_qa_contact_sheet(frames: list[tuple[int, float, np.ndarray]], out_path: Path) -> None:
    cols, rows = 3, 2
    tile_w, tile_h = 360, 480
    hdr_h = 32
    gap = 10
    sheet_w = cols * tile_w + (cols + 1) * gap
    sheet_h = rows * (tile_h + hdr_h) + (rows + 1) * gap
    sheet = Image.new("RGB", (sheet_w, sheet_h), (16, 16, 20))
    draw = ImageDraw.Draw(sheet)
    label_font, _ = load_font(FONT_NOTO_SC, 16)

    for idx, (fidx, tsec, arr) in enumerate(frames[:6]):
        r, c = divmod(idx, cols)
        ox = gap + c * (tile_w + gap)
        oy = gap + r * (tile_h + hdr_h + gap)
        draw.rectangle([ox, oy, ox + tile_w, oy + hdr_h], fill=(28, 28, 36))
        draw.text((ox + 10, oy + 6), f"f{fidx:04d}  |  t={tsec:.2f}s", font=label_font, fill=(240, 240, 246))
        thumb = Image.fromarray(arr).resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        sheet.paste(thumb, (ox, oy + hdr_h))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="PNG")


def run_render(cfg: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    photos_raw = cfg.get("photos")
    if isinstance(photos_raw, str):
        photos_list = [photos_raw]
    elif isinstance(photos_raw, list) and photos_raw:
        photos_list = [str(p).strip() for p in photos_raw if str(p).strip()]
    else:
        single = cfg.get("photo") or cfg.get("source")
        photos_list = [str(single).strip()] if single else []

    if not photos_list:
        raise RenderError("MISSING_PHOTOS", "At least one photo path is required in `photos`.", "Pass `photos: [\"inputs/p1.jpg\", ...]`.")

    resolved_paths = [resolve_input_path(p, f"photos[{i}]") for i, p in enumerate(photos_list)]

    # Load unique source images once
    src_images: list[Image.Image] = []
    for i, p in enumerate(resolved_paths):
        try:
            src_images.append(ImageOps.exif_transpose(Image.open(p)).convert("RGB"))
        except Exception as exc:
            raise RenderError("INVALID_PHOTO", f"Cannot decode photos[{i}]: {exc}", "Provide valid JPG/PNG/WebP images.")

    # Parse entries / text
    raw_entries = cfg.get("entries") or cfg.get("text") or cfg.get("pages_text")
    if isinstance(raw_entries, str):
        raw_list: list[Any] = [raw_entries]
    elif isinstance(raw_entries, list):
        raw_list = raw_entries
    else:
        raw_list = []

    full_reel = bool(cfg.get("full_reel", False))
    explicit_pages = cfg.get("pages")
    if explicit_pages is not None:
        num_pages = int(np.clip(int(explicit_pages), 1, 20))
    elif full_reel:
        num_pages = MAX_DEFAULT_PAGES
    else:
        num_pages = int(np.clip(max(len(src_images), len(raw_list)), 1, MAX_DEFAULT_PAGES))

    if "frames_per_page" in cfg:
        frames_per_page = int(np.clip(int(cfg["frames_per_page"]), 30, 180))
    elif "seconds_per_page" in cfg:
        frames_per_page = int(np.clip(round(float(cfg["seconds_per_page"]) * FPS), 30, 180))
    else:
        frames_per_page = DEFAULT_FRAMES_PER_PAGE

    slide_frames = int(np.clip(int(cfg.get("slide_frames", DEFAULT_SLIDE_FRAMES)), 6, max(6, frames_per_page // 3)))
    font_style = str(cfg.get("font_style", "schoolbell")).strip().lower()

    # Optional per-photo focuses
    focus_cfg = cfg.get("focus")
    user_focuses: list[tuple[float, float]] = []
    if isinstance(focus_cfg, list) and focus_cfg:
        if isinstance(focus_cfg[0], (int, float)) and len(focus_cfg) >= 2:
            user_focuses = [(float(focus_cfg[0]), float(focus_cfg[1]))]
        elif isinstance(focus_cfg[0], (list, tuple)):
            for f in focus_cfg:
                if isinstance(f, (list, tuple)) and len(f) >= 2:
                    user_focuses.append((float(f[0]), float(f[1])))

    # Build per-page base photos (oversampled 1.07x for smooth Ken Burns) & pre-rendered overlays
    os_w = int(round(CANVAS_W * 1.07))
    os_h = int(round(CANVAS_H * 1.07))
    page_photos: list[Image.Image] = []
    page_overlays: list[np.ndarray] = []
    glyph_ok = True

    for i in range(num_pages):
        src_idx = i % len(src_images)
        cycle_num = i // len(src_images)
        if i < len(user_focuses):
            foc = user_focuses[i]
        elif cycle_num == 0 and src_idx < len(user_focuses):
            foc = user_focuses[src_idx]
        else:
            foc = VARIED_FOCUSES[i % len(VARIED_FOCUSES)]
        base_img = polish_photo(cover_crop_image(src_images[src_idx], os_w, os_h, foc))
        page_photos.append(base_img)

        raw_item = raw_list[i] if i < len(raw_list) else DEFAULT_ENTRIES[i % len(DEFAULT_ENTRIES)]
        entry = parse_entry(raw_item, i)
        ov, ok = render_page_overlay(entry, i, num_pages, font_style, CANVAS_W, CANVAS_H)
        glyph_ok = glyph_ok and ok
        page_overlays.append(ov)

    total_frames = num_pages * frames_per_page
    duration_sec = total_frames / FPS

    # Audio resolution: explicit bgm_path or bundled assets/reference.m4a, else clean silent MP4 (-an)
    audio_mode = str(cfg.get("audio_mode", "reference")).strip().lower()
    bgm_raw = cfg.get("bgm_path") or cfg.get("audio")
    audio_input_path: Path | None = None
    audio_source = "silent"
    if audio_mode != "mute":
        if bgm_raw:
            audio_input_path = resolve_input_path(str(bgm_raw), "bgm_path")
            audio_source = "custom_bgm"
        else:
            for cand_name in ("reference.m4a", "reference.mp3", "reference.wav"):
                cand = SKILL_ROOT / "assets" / cand_name
                if cand.is_file():
                    audio_input_path = cand
                    audio_source = "reference_bgm"
                    break

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RenderError("FFMPEG_NOT_FOUND", "ffmpeg is not installed in PATH.", "Ensure ffmpeg is available in the sandbox.")

    outputs_dir = out_dir / "outputs"
    work_dir = out_dir / "work"
    outputs_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    mp4_path = outputs_dir / "final.mp4"
    qa_path = work_dir / "qa_keyframes.png"

    cmd = [
        ffmpeg_bin,
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{CANVAS_W}x{CANVAS_H}",
        "-r",
        str(FPS),
        "-i",
        "pipe:0",
    ]
    if audio_input_path is not None:
        cmd.extend(["-i", str(audio_input_path)])
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium", "-movflags", "+faststart"])
    if audio_input_path is not None:
        cmd.extend(["-c:a", "aac", "-b:a", "128k", "-shortest"])
    else:
        cmd.append("-an")
    cmd.append(str(mp4_path))

    # Choose 6 distinct representative QA frames (pages + smooth slide transitions, zero duplicate pages)
    qa_set: set[int] = set()
    if num_pages == 1:
        for frac in (0.10, 0.28, 0.45, 0.62, 0.78, 0.92):
            qa_set.add(int(round(frac * (total_frames - 1))))
    elif num_pages <= 5:
        for p_idx in range(num_pages):
            qa_set.add(p_idx * frames_per_page + int(frames_per_page * 0.40))
        for p_idx in range(num_pages - 1):
            if len(qa_set) < 6:
                qa_set.add((p_idx + 1) * frames_per_page - slide_frames // 2)
        while len(qa_set) < 6:
            qa_set.add(min(total_frames - 1, (len(qa_set) * total_frames) // 7))
    else:
        sample_pages = sorted({int(round(k * (num_pages - 1) / 4.0)) for k in range(5)})
        for p_idx in sample_pages:
            qa_set.add(p_idx * frames_per_page + int(frames_per_page * 0.40))
        qa_set.add(frames_per_page - slide_frames // 2)
        while len(qa_set) < 6:
            qa_set.add(min(total_frames - 1, (len(qa_set) * total_frames) // 7))

    qa_frames: list[tuple[int, float, np.ndarray]] = []

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, shell=False)
    assert proc.stdin is not None
    try:
        for f_idx in range(total_frames):
            page_idx = f_idx // frames_per_page
            local_f = f_idx % frames_per_page
            prog = local_f / max(1, frames_per_page - 1)
            pan_dir = 1 if (page_idx % 2 == 0) else -1
            curr_photo = sample_ken_burns(page_photos[page_idx], prog, zoom_amount=0.032, pan_dir=pan_dir)
            curr_u8 = composite_page_frame(curr_photo, page_overlays[page_idx])

            if page_idx < num_pages - 1 and local_f >= (frames_per_page - slide_frames):
                slide_u = (local_f - (frames_per_page - slide_frames) + 1) / float(slide_frames)
                next_idx = page_idx + 1
                next_photo = sample_ken_burns(page_photos[next_idx], 0.0, zoom_amount=0.032, pan_dir=(1 if next_idx % 2 == 0 else -1))
                next_u8 = composite_page_frame(next_photo, page_overlays[next_idx])
                frame_u8 = slide_horizontal(curr_u8, next_u8, slide_u)
            else:
                frame_u8 = curr_u8

            proc.stdin.write(frame_u8.tobytes())
            if f_idx in qa_set:
                qa_frames.append((f_idx, f_idx / FPS, frame_u8.copy()))

        proc.stdin.close()
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        ret = proc.wait()
        if ret != 0:
            raise RenderError(
                "FFMPEG_ENCODE_FAILED",
                f"ffmpeg exited with status {ret}.",
                "Verify ffmpeg and input audio format.",
                {"stderr": stderr_bytes.decode("utf-8", errors="replace")[:500]},
            )
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        raise

    qa_frames.sort(key=lambda item: item[0])
    make_qa_contact_sheet(qa_frames, qa_path)

    cwd = Path.cwd().resolve()
    try:
        rel_mp4 = mp4_path.resolve().relative_to(cwd).as_posix()
        rel_qa = qa_path.resolve().relative_to(cwd).as_posix()
    except ValueError:
        rel_mp4 = mp4_path.as_posix()
        rel_qa = qa_path.as_posix()

    return {
        "status": "success",
        "artifact": {
            "type": "video/mp4",
            "relative_path": rel_mp4,
            "width": CANVAS_W,
            "height": CANVAS_H,
            "fps": FPS,
            "frames": total_frames,
            "duration_sec": round(duration_sec, 3),
            "has_audio": audio_input_path is not None,
        },
        "qa": {
            "keyframes_relative_path": rel_qa,
        },
        "metadata": {
            "pages": num_pages,
            "frames_per_page": frames_per_page,
            "slide_frames": slide_frames,
            "photo_count": len(src_images),
            "audio_source": audio_source,
        },
        "checks": {
            "glyph_coverage": "ok" if glyph_ok else "partial",
            "external_network_urls": 0,
        },
        "visual_review": "not_performed",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Handwritten Column Diary (a13) offline renderer.")
    parser.add_argument("--out", required=True, help="Output directory inside workspace.")
    parser.add_argument("--config-json", dest="config_json", default=None, help="JSON config string.")
    parser.add_argument("--config", dest="config_path", default=None, help="Optional JSON config file or '-' for stdin.")
    args = parser.parse_args()

    try:
        if args.config_json is not None:
            cfg = json.loads(args.config_json)
        elif args.config_path == "-":
            cfg = json.loads(sys.stdin.read())
        elif args.config_path is not None:
            cfg = json.loads(Path(args.config_path).read_text(encoding="utf-8"))
        else:
            raise RenderError("MISSING_CONFIG", "No --config-json provided.", "Pass task parameters via --config-json '<json>'.")
        if not isinstance(cfg, dict):
            raise RenderError("INVALID_CONFIG", "Config root must be a JSON object.", "Pass a JSON object.")

        emit_json(run_render(cfg, Path(args.out)))
        return 0
    except RenderError as err:
        emit_json({"status": "failed", "error": {"code": err.code, "message": err.message, "remedy": err.remedy, "details": err.details}})
        return 1
    except json.JSONDecodeError as exc:
        emit_json({"status": "failed", "error": {"code": "INVALID_JSON", "message": f"Invalid JSON: {exc}", "remedy": "Ensure valid JSON in --config-json.", "details": {}}})
        return 1
    except Exception as exc:
        emit_json({"status": "failed", "error": {"code": "UNEXPECTED_ERROR", "message": str(exc), "remedy": "Check inputs and retry once.", "details": {}}})
        return 1


if __name__ == "__main__":
    sys.exit(main())
