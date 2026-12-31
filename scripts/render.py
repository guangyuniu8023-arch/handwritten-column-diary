#!/usr/bin/env python3
"""Offline fixed-script renderer for `handwritten-column-diary` (a13 · 在碎片生活里埋藏不芽的甜).

Generates an 810x1080 (3:4) @ 30fps H.264 MP4 horizontal-sliding photo & video diary:
  - Unlimited 1..N mixed photo & video support (photos use gentle Ken Burns push-in; video clips
    decode live 30fps frames cleanly via ffmpeg with automatic seamless looping if shorter than page).
  - Authentic tilted handwritten Chinese vertical column (ZCOOLKuaiLe / LongCang, 2x supersampled)
    with tall narrow sketchy all-caps English handwriting default (AmaticSC-Bold, plus optional
    Schoolbell / IndieFlower), cycling vivid marker colors
    (#fff078, #3a6bff, #ff9e5e, #ff69a8, #3dff9a, #9fc2ff) and strictly clamped inside safe margins
    for guaranteed ZERO edge clipping.
  - Clean two-line Chinese diary note (NotoSansSC-Bold) over a delicate bottom dark veil.
  - Smooth quintic horizontal slide transitions during the last 12 frames of each page.
  - Clean audio policy: explicit `bgm_path` or bundled `assets/reference.m4a`, else silent (`-an`).
"""
from __future__ import annotations

import argparse
import json
import math
import re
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
FULL_REEL_MIN_PAGES = 11

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}

SKILL_ROOT = Path(__file__).resolve().parent.parent
FONTS_DIR = SKILL_ROOT / "assets" / "fonts"
FONT_KUAILE = FONTS_DIR / "ZCOOLKuaiLe-Regular.ttf"
FONT_LONGCANG = FONTS_DIR / "LongCang-Regular.ttf"
FONT_NOTO_SC = FONTS_DIR / "NotoSansSC-Bold.ttf"
FONT_AMATIC = FONTS_DIR / "AmaticSC-Bold.ttf"
FONT_SCHOOLBELL = FONTS_DIR / "Schoolbell-Regular.ttf"
FONT_INDIE = FONTS_DIR / "IndieFlower-Regular.ttf"

# Vivid diary marker ink palette faithful to a13 reference strip
DEFAULT_COLORS = [
    "#fff078",  # vivid lemon yellow
    "#3a6bff",  # electric cobalt blue
    "#ff9e5e",  # warm tangerine peach
    "#ff69a8",  # vivid rose pink
    "#3dff9a",  # luminous mint green
    "#9fc2ff",  # soft periwinkle sky
    "#ffe815",  # sunflower yellow
    "#ff9ec6",  # cotton candy rose
    "#5ce1e6",  # bright cyan aqua
    "#ff9e64",  # warm coral apricot
    "#b8f28c",  # fresh lime mint
]

# Editorial tilted column angles (degrees, PIL CCW positive) & balanced safe anchors
DEFAULT_ANGLES = [-8.5, 9.5, -5.5, 8.0, -9.5, -6.5, 8.5, -7.5, 6.5, -9.0, 7.5]
DEFAULT_ANCHORS = [
    (0.54, 0.43),
    (0.58, 0.44),
    (0.49, 0.42),
    (0.54, 0.41),
    (0.51, 0.43),
    (0.47, 0.42),
    (0.56, 0.43),
    (0.46, 0.44),
    (0.53, 0.42),
    (0.48, 0.43),
    (0.52, 0.43),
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
    "把此刻 / 的微光 / 悄悄 / 收进 / 这一帧|寻常日子里的片刻|也值得被温柔记住",
    "慢下来 / 看看 / 眼前的 / 小世界|把细碎的生活折进相册|每一页都有余温",
    "风吹过 / 街角时 / 留住 / 一点甜|走过的寻常路途|藏着刚好的心事",
    "安静 / 停顿的 / 几秒钟 / 刚刚好|让时间稍微放慢|把这一刻留给以后",
    "日常里 / 没说出口 / 的那句 / 很喜欢|平凡画面里的亮色|拼成完整的日记",
    "把今天 / 看到的 / 颜色 / 写下来|零碎的小确幸|凑成不芽的甜",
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


def is_video_path(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTS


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
    for fallback in (FONT_KUAILE, FONT_LONGCANG, FONT_NOTO_SC, FONT_AMATIC, FONT_SCHOOLBELL, FONT_INDIE):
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


def polish_frame_array(arr_u8: np.ndarray) -> np.ndarray:
    """Fast subtle editorial contrast/saturation polish for live video frames (float32 0..1)."""
    f = arr_u8.astype(np.float32) / 255.0
    f = np.clip((f - 0.5) * 1.04 + 0.5, 0.0, 1.0)
    luma = (0.299 * f[..., 0] + 0.587 * f[..., 1] + 0.114 * f[..., 2])[..., None]
    f = np.clip(luma + (f - luma) * 1.05, 0.0, 1.0)
    return f


def extract_video_first_frame(ffmpeg_bin: str, video_path: Path, focus: tuple[float, float]) -> np.ndarray:
    """Extract and cover-crop the first frame of a video clip via ffmpeg (returns float32 HxWx3)."""
    fx = float(np.clip(focus[0], 0.0, 1.0))
    fy = float(np.clip(focus[1], 0.0, 1.0))
    vf = (
        f"scale={CANVAS_W}:{CANVAS_H}:force_original_aspect_ratio=increase,"
        f"crop={CANVAS_W}:{CANVAS_H}:(iw-{CANVAS_W})*{fx:.3f}:(ih-{CANVAS_H})*{fy:.3f}"
    )
    cmd = [
        ffmpeg_bin,
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vf",
        vf,
        "-vframes",
        "1",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False)
    expected = CANVAS_W * CANVAS_H * 3
    if res.returncode != 0 or len(res.stdout) < expected:
        raise RenderError(
            "INVALID_VIDEO",
            f"Cannot decode video clip '{video_path.name}'.",
            "Provide a valid H.264/MP4/MOV/WebM video clip or image file.",
            {"stderr": res.stderr.decode("utf-8", errors="replace")[:300]},
        )
    arr = np.frombuffer(res.stdout[:expected], dtype=np.uint8).reshape((CANVAS_H, CANVAS_W, 3))
    return polish_frame_array(arr)


def open_video_page_stream(
    ffmpeg_bin: str,
    video_path: Path,
    focus: tuple[float, float],
    frames_needed: int,
) -> subprocess.Popen[bytes]:
    """Stream exact cover-cropped 30fps RGB24 frames for one video page, looping seamlessly if short."""
    fx = float(np.clip(focus[0], 0.0, 1.0))
    fy = float(np.clip(focus[1], 0.0, 1.0))
    vf = (
        f"fps={FPS},"
        f"scale={CANVAS_W}:{CANVAS_H}:force_original_aspect_ratio=increase,"
        f"crop={CANVAS_W}:{CANVAS_H}:(iw-{CANVAS_W})*{fx:.3f}:(ih-{CANVAS_H})*{fy:.3f}"
    )
    cmd = [
        ffmpeg_bin,
        "-loglevel",
        "error",
        "-stream_loop",
        "-1",
        "-i",
        str(video_path),
        "-vf",
        vf,
        "-vframes",
        str(frames_needed),
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False)


def wrap_vertical_column(text: str, max_chars_per_line: int = 9) -> list[str]:
    """Wrap Chinese or English phrase into a sleek tall stacked editorial diary column (4-6 lines)."""
    raw = text.strip()
    if not raw:
        return ["此刻", "微光"]
    if "\n" in raw:
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        return [ln if contains_cjk(ln) else ln.upper() for ln in lines[:8]]
    if "/" in raw:
        lines = [ln.strip() for ln in raw.split("/") if ln.strip()]
        return [ln if contains_cjk(ln) else ln.upper() for ln in lines[:8]]

    if contains_cjk(raw):
        # Split on natural Chinese pauses first, then keep each stacked line to 2-5 characters
        clauses = [c.strip() for c in re.split(r"[，。！？、；\s]+", raw) if c.strip()]
        lines: list[str] = []
        for cl in clauses:
            if len(cl) <= 5:
                lines.append(cl)
            else:
                n_parts = max(2, int(math.ceil(len(cl) / 4.0)))
                step = int(math.ceil(len(cl) / float(n_parts)))
                for i in range(0, len(cl), step):
                    lines.append(cl[i : i + step])
        # If only 1-2 lines and >= 6 chars, break into balanced 2-4 char lines for tall column rhythm
        if len(lines) <= 2 and len(raw) >= 6:
            clean = re.sub(r"[，。！？、；\s]+", "", raw)
            target_lines = 4 if len(clean) <= 12 else 5
            step = max(2, int(math.ceil(len(clean) / float(target_lines))))
            lines = [clean[i : i + step] for i in range(0, len(clean), step)]
        return lines[:7]

    words = raw.upper().split()
    lines_en: list[str] = []
    cur = ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= max_chars_per_line:
            cur = cur + " " + w
        else:
            lines_en.append(cur)
            cur = w
    if cur:
        lines_en.append(cur)
    if len(lines_en) <= 3 and len(words) >= 4:
        lines_en = words[:8]
    return lines_en[:8]


def parse_entry(raw_item: Any, idx: int) -> dict[str, Any]:
    default_color = DEFAULT_COLORS[idx % len(DEFAULT_COLORS)]
    default_angle = DEFAULT_ANGLES[idx % len(DEFAULT_ANGLES)]
    default_anchor = DEFAULT_ANCHORS[idx % len(DEFAULT_ANCHORS)]

    if isinstance(raw_item, dict):
        col = str(
            raw_item.get(
                "column",
                raw_item.get(
                    "cn",
                    raw_item.get("title", raw_item.get("en", "")),
                ),
            )
        ).strip()
        line1 = str(raw_item.get("line1", raw_item.get("sub1", raw_item.get("cn1", "")))).strip()
        line2 = str(raw_item.get("line2", raw_item.get("sub2", raw_item.get("cn2", "")))).strip()
        if not col and isinstance(raw_item.get("text"), str):
            parts = [p.strip() for p in raw_item["text"].split("|")]
            col = parts[0] if len(parts) >= 1 else ""
            line1 = line1 or (parts[1] if len(parts) >= 2 else "")
            line2 = line2 or (parts[2] if len(parts) >= 3 else "")
        color = str(raw_item.get("color", default_color))
        angle = float(raw_item.get("angle", default_angle))
        x = float(raw_item.get("x", default_anchor[0]))
        y = float(raw_item.get("y", default_anchor[1]))
        return {
            "column": col or "此刻 / 微光",
            "line1": line1,
            "line2": line2,
            "color": color,
            "angle": float(np.clip(angle, -20.0, 20.0)),
            "x": float(np.clip(x, 0.24, 0.76)),
            "y": float(np.clip(y, 0.24, 0.64)),
        }

    s = str(raw_item).strip()
    parts = [p.strip() for p in s.split("|")]
    col = parts[0] if len(parts) >= 1 and parts[0] else "此刻 / 微光"
    line1 = parts[1] if len(parts) >= 2 else ""
    line2 = parts[2] if len(parts) >= 3 else ""
    return {
        "column": col,
        "line1": line1,
        "line2": line2,
        "color": default_color,
        "angle": default_angle,
        "x": default_anchor[0],
        "y": default_anchor[1],
    }


def brighten_for_subtitle(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """Lift darker marker colors (like cobalt blue) so delicate bottom diary notes stay crisp."""
    r, g, b = rgb
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    mix = 0.50 if luma < 145 else 0.24
    nr = int(round(r * (1.0 - mix) + 255 * mix))
    ng = int(round(g * (1.0 - mix) + 252 * mix))
    nb = int(round(b * (1.0 - mix) + 245 * mix))
    return (nr, ng, nb)


def select_column_font(has_cjk: bool, font_style: str) -> Path:
    style = font_style.strip().lower()
    if has_cjk:
        if style in {"longcang", "brush", "calligraphy"}:
            return FONT_LONGCANG
        return FONT_KUAILE
    if style == "schoolbell":
        return FONT_SCHOOLBELL
    if style in {"indie", "indieflower"}:
        return FONT_INDIE
    return FONT_AMATIC


def render_page_overlay(
    entry: dict[str, Any],
    page_idx: int,
    total_pages: int,
    font_style: str,
    w: int,
    h: int,
) -> tuple[np.ndarray, bool]:
    """Pre-render static RGBA graphic overlay for a page with strict zero-clipping bounding-box clamping."""
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    all_ok = True

    # 1. Subtle bottom gradient veil so delicate 2-line Chinese diary note is always clean & legible
    veil_h = int(round(h * 0.22))
    ys = np.linspace(0.0, 1.0, veil_h, dtype=np.float32)
    alpha_curve = (ys ** 1.75) * 0.46
    veil_rgba = np.zeros((veil_h, w, 4), dtype=np.uint8)
    veil_rgba[..., 0] = 8
    veil_rgba[..., 1] = 10
    veil_rgba[..., 2] = 14
    veil_rgba[..., 3] = np.clip(np.rint(alpha_curve[:, None] * 255.0), 0, 255).astype(np.uint8)
    overlay.alpha_composite(Image.fromarray(veil_rgba, mode="RGBA"), dest=(0, h - veil_h))

    # 2. Tilted vertical handwritten column (2x supersampled, authentic a13 marker feel)
    accent_rgb = parse_hex_color(entry["color"], (255, 240, 120))
    lines = wrap_vertical_column(entry["column"], max_chars_per_line=9)
    has_cjk_col = any(contains_cjk(ln) for ln in lines)

    ss = 2
    col_font_path = select_column_font(has_cjk_col, font_style)
    if has_cjk_col:
        # Chunky, expressive handwritten Chinese vertical column matching a13's playful marker presence
        base_fs = 62 if len(lines) <= 4 else (56 if len(lines) <= 5 else 50)
        if col_font_path == FONT_LONGCANG:
            base_fs = int(round(base_fs * 1.12))
        longest_len = max((len(ln) for ln in lines), default=3)
        if longest_len >= 6:
            base_fs = int(round(base_fs * 0.80))
        elif longest_len >= 5:
            base_fs = int(round(base_fs * 0.88))
    else:
        base_fs = 52 if len(lines) <= 5 else (48 if len(lines) <= 7 else 44)
        longest_len = max((len(ln) for ln in lines), default=6)
        if longest_len >= 10:
            base_fs = int(round(base_fs * 0.82))
        elif longest_len >= 8:
            base_fs = int(round(base_fs * 0.90))
        if col_font_path == FONT_AMATIC:
            # Amatic SC is tall & narrow; scale ~1.22x larger to match a13's sketchy all-caps silhouette
            base_fs = int(round(base_fs * 1.22))

    font_hi, ok1 = load_font(col_font_path, base_fs * ss)
    all_ok = all_ok and ok1

    tmp_img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    tmp_draw = ImageDraw.Draw(tmp_img)
    line_metrics: list[tuple[str, int, int, int, int]] = []
    max_lw = 0
    total_lh = 0
    if has_cjk_col:
        line_gap = int(round(base_fs * 0.17 * ss))
    elif col_font_path == FONT_AMATIC:
        line_gap = int(round(base_fs * 0.10 * ss))
    else:
        line_gap = int(round(base_fs * 0.14 * ss))
    for ln in lines:
        bb = tmp_draw.textbbox((0, 0), ln, font=font_hi, stroke_width=2 * ss)
        lw = bb[2] - bb[0]
        lh = bb[3] - bb[1]
        line_metrics.append((ln, lw, lh, bb[0], bb[1]))
        max_lw = max(max_lw, lw)
        total_lh += lh + line_gap
    total_lh = max(1, total_lh - line_gap)

    # Extra generous padding so jitter + shadow + stroke NEVER clip inside pre-rotation sprite
    pad = 84 * ss
    box_w = max_lw + pad * 2
    box_h = total_lh + pad * 2

    sh_layer = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    sh_draw = ImageDraw.Draw(sh_layer)
    fg_layer = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    fg_draw = ImageDraw.Draw(fg_layer)

    if col_font_path == FONT_LONGCANG:
        stroke_w = max(1, int(round(1.1 * ss)))
    elif col_font_path == FONT_AMATIC:
        stroke_w = max(1, int(round(1.0 * ss)))
    else:
        stroke_w = max(1, int(round(0.85 * ss)))
    cur_y = pad
    for li, (ln, lw, lh, bx0, by0) in enumerate(line_metrics):
        jitter_x = int(round(math.sin((page_idx + 1) * 1.9 + li * 1.45) * 6.5 * ss))
        lx = int(round((box_w - lw) * 0.5)) - bx0 + jitter_x
        ly = cur_y - by0
        sh_draw.text(
            (lx + 3 * ss, ly + 4 * ss),
            ln,
            font=font_hi,
            fill=(8, 10, 16, 155),
            stroke_width=2 * ss,
            stroke_fill=(8, 10, 16, 120),
        )
        fg_draw.text(
            (lx, ly),
            ln,
            font=font_hi,
            fill=(*accent_rgb, 252),
            stroke_width=stroke_w,
            stroke_fill=(*accent_rgb, 252),
        )
        cur_y += lh + line_gap

    sh_blur = sh_layer.filter(ImageFilter.GaussianBlur(radius=4.0 * ss))
    col_hi = Image.alpha_composite(sh_blur, fg_layer)

    # Rotate with expand=True, crop to exact tight alpha bbox, and strictly clamp inside safe frame!
    angle = entry["angle"]
    col_rot_hi = col_hi.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    tight_bb = col_rot_hi.getbbox()
    if tight_bb is not None:
        col_rot_hi = col_rot_hi.crop(tight_bb)

    margin_x = 46
    margin_top = 64
    margin_bot = h - 178
    max_allowed_w = min(int(round(w * 0.48)), w - 2 * margin_x)
    max_allowed_h = min(int(round(h * 0.58)), margin_bot - margin_top)

    rot_w = max(1, int(round(col_rot_hi.width / ss)))
    rot_h = max(1, int(round(col_rot_hi.height / ss)))
    fit_scale = min(1.0, max_allowed_w / max(1, rot_w), max_allowed_h / max(1, rot_h))
    rot_w = max(1, int(round(rot_w * fit_scale)))
    rot_h = max(1, int(round(rot_h * fit_scale)))
    col_lo = col_rot_hi.resize((rot_w, rot_h), Image.Resampling.LANCZOS)

    # Clamp center strictly within [margin + rot_w/2, W - margin - rot_w/2] -> ZERO edge clipping!
    cx = float(np.clip(w * entry["x"], margin_x + rot_w * 0.5, w - margin_x - rot_w * 0.5))
    cy = float(np.clip(h * entry["y"], margin_top + rot_h * 0.5, margin_bot - rot_h * 0.5))
    px = int(round(cx - rot_w * 0.5))
    py = int(round(cy - rot_h * 0.5))
    px = max(margin_x, min(w - margin_x - rot_w, px))
    py = max(margin_top, min(margin_bot - rot_h, py))
    overlay.alpha_composite(col_lo, dest=(px, py))

    # 3. Clean delicate two-line bottom Chinese diary note (NotoSansSC-Bold, strictly inside margins)
    sub_lines = [s for s in (entry.get("line1", ""), entry.get("line2", "")) if s]
    if sub_lines:
        sub_rgb = brighten_for_subtitle(accent_rgb)
        sub_fs = 23
        sub_font, ok2 = load_font(FONT_NOTO_SC, sub_fs)
        all_ok = all_ok and ok2

        # Auto-fit subtitle font size if a long line is passed so it never clips left/right
        max_sub_w = w - 84
        for _ in range(8):
            widest = max(tmp_draw.textbbox((0, 0), sln, font=sub_font)[2] for sln in sub_lines[:2])
            if widest <= max_sub_w or sub_fs <= 15:
                break
            sub_fs -= 1
            sub_font, _ = load_font(FONT_NOTO_SC, sub_fs)

        sub_layer = Image.new("RGBA", (w, 160), (0, 0, 0, 0))
        sub_sh = Image.new("RGBA", (w, 160), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sub_layer)
        shd = ImageDraw.Draw(sub_sh)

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

    # 4. Ultra-subtle minimalist editorial page index at top margin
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
    """Fast subtle Ken Burns push-in on an oversampled (1.07x) base photo."""
    ow, oh = photo_rgb.size
    scale = 1.0 + zoom_amount * prog
    crop_w = CANVAS_W / scale
    crop_h = CANVAS_H / scale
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

    sw = min(22, split_x)
    if sw > 2:
        grad = np.linspace(0.0, 0.34, sw, dtype=np.float32)[None, :, None]
        region = out[:, split_x - sw : split_x].astype(np.float32)
        out[:, split_x - sw : split_x] = np.clip(np.rint(region * (1.0 - grad)), 0, 255).astype(np.uint8)
    return out


def make_qa_contact_sheet(frames: list[tuple[int, float, str, np.ndarray]], out_path: Path) -> None:
    cols, rows = 3, 2
    tile_w, tile_h = 360, 480
    hdr_h = 32
    gap = 10
    sheet_w = cols * tile_w + (cols + 1) * gap
    sheet_h = rows * (tile_h + hdr_h) + (rows + 1) * gap
    sheet = Image.new("RGB", (sheet_w, sheet_h), (16, 16, 20))
    draw = ImageDraw.Draw(sheet)
    label_font, _ = load_font(FONT_NOTO_SC, 16)

    for idx, (fidx, tsec, tag, arr) in enumerate(frames[:6]):
        r, c = divmod(idx, cols)
        ox = gap + c * (tile_w + gap)
        oy = gap + r * (tile_h + hdr_h + gap)
        draw.rectangle([ox, oy, ox + tile_w, oy + hdr_h], fill=(28, 28, 36))
        draw.text((ox + 10, oy + 6), f"{tag} | f{fidx:04d} ({tsec:.2f}s)", font=label_font, fill=(240, 240, 246))
        thumb = Image.fromarray(arr).resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        sheet.paste(thumb, (ox, oy + hdr_h))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="PNG")


def run_render(cfg: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RenderError("FFMPEG_NOT_FOUND", "ffmpeg is not installed in PATH.", "Ensure ffmpeg is available in the sandbox.")

    # Accept mixed photos and/or video clips via `media` or `photos` (unlimited 1..N count)
    raw_media = cfg.get("media") if cfg.get("media") is not None else cfg.get("photos")
    if isinstance(raw_media, str):
        media_list = [raw_media.strip()] if raw_media.strip() else []
    elif isinstance(raw_media, list) and raw_media:
        media_list = [str(p).strip() for p in raw_media if str(p).strip()]
    else:
        single = cfg.get("photo") or cfg.get("video") or cfg.get("source")
        media_list = [str(single).strip()] if single else []

    if not media_list:
        raise RenderError("MISSING_MEDIA", "At least one photo or video path is required.", "Pass 1..N relative paths in `photos` or `media`.")

    resolved_paths = [resolve_input_path(p, f"photos[{i}]") for i, p in enumerate(media_list)]

    # Load images once; register videos cleanly (validated via ffmpeg first-frame extraction)
    src_items: list[dict[str, Any]] = []
    photo_count = 0
    video_count = 0
    for i, p in enumerate(resolved_paths):
        if is_video_path(p):
            src_items.append({"kind": "video", "path": p})
            video_count += 1
        else:
            try:
                img = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
            except Exception as exc:
                raise RenderError("INVALID_PHOTO", f"Cannot decode photos[{i}]: {exc}", "Provide valid JPG/PNG/WebP images or MP4/MOV clips.")
            src_items.append({"kind": "photo", "image": img, "path": p})
            photo_count += 1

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
        num_pages = max(1, int(explicit_pages))
    elif full_reel:
        num_pages = max(len(src_items), FULL_REEL_MIN_PAGES)
    else:
        num_pages = max(1, max(len(src_items), len(raw_list)))

    if "frames_per_page" in cfg:
        frames_per_page = int(np.clip(int(cfg["frames_per_page"]), 30, 240))
    elif "seconds_per_page" in cfg:
        frames_per_page = int(np.clip(round(float(cfg["seconds_per_page"]) * FPS), 30, 240))
    else:
        frames_per_page = DEFAULT_FRAMES_PER_PAGE

    slide_frames = int(np.clip(int(cfg.get("slide_frames", DEFAULT_SLIDE_FRAMES)), 6, max(6, frames_per_page // 3)))
    font_style = str(cfg.get("font_style", "kuaile")).strip().lower()

    # Optional per-page focuses
    focus_cfg = cfg.get("focus")
    user_focuses: list[tuple[float, float]] = []
    if isinstance(focus_cfg, list) and focus_cfg:
        if isinstance(focus_cfg[0], (int, float)) and len(focus_cfg) >= 2:
            user_focuses = [(float(focus_cfg[0]), float(focus_cfg[1]))]
        elif isinstance(focus_cfg[0], (list, tuple)):
            for f in focus_cfg:
                if isinstance(f, (list, tuple)) and len(f) >= 2:
                    user_focuses.append((float(f[0]), float(f[1])))

    # Build per-page media specs & pre-rendered graphic overlays
    os_w = int(round(CANVAS_W * 1.07))
    os_h = int(round(CANVAS_H * 1.07))
    page_specs: list[dict[str, Any]] = []
    page_overlays: list[np.ndarray] = []
    glyph_ok = True

    for i in range(num_pages):
        src_idx = i % len(src_items)
        cycle_num = i // len(src_items)
        if i < len(user_focuses):
            foc = user_focuses[i]
        elif cycle_num == 0 and src_idx < len(user_focuses):
            foc = user_focuses[src_idx]
        else:
            foc = VARIED_FOCUSES[i % len(VARIED_FOCUSES)]

        item = src_items[src_idx]
        if item["kind"] == "photo":
            base_img = polish_photo(cover_crop_image(item["image"], os_w, os_h, foc))
            first_f = sample_ken_burns(base_img, 0.0, zoom_amount=0.032, pan_dir=(1 if i % 2 == 0 else -1))
            page_specs.append({"kind": "photo", "image": base_img, "first_frame": first_f})
        else:
            first_f = extract_video_first_frame(ffmpeg_bin, item["path"], foc)
            page_specs.append({"kind": "video", "path": item["path"], "focus": foc, "first_frame": first_f})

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

    # Choose 6 clean QA frames: prioritize static mid-page frames across pages + 1 labeled slide frame
    qa_plan: dict[int, str] = {}
    if num_pages == 1:
        for k, frac in enumerate((0.10, 0.28, 0.45, 0.62, 0.78, 0.92)):
            qa_plan[int(round(frac * (total_frames - 1)))] = f"P1-{k + 1}"
    elif num_pages <= 5:
        for p_idx in range(num_pages):
            mid_f = p_idx * frames_per_page + int(frames_per_page * 0.38)
            kind_lbl = "Vid" if page_specs[p_idx]["kind"] == "video" else "Img"
            qa_plan[mid_f] = f"P{p_idx + 1} {kind_lbl}"
        # Add 1 clearly labeled horizontal slide transition
        if len(qa_plan) < 6:
            sl_f = frames_per_page - slide_frames // 2
            qa_plan[sl_f] = "Slide P1>2"
        # Add 1 late-page frame (e.g. showing live video motion or final page push-in)
        if len(qa_plan) < 6:
            late_p = num_pages - 1
            late_f = late_p * frames_per_page + int(frames_per_page * 0.76)
            kind_lbl = "Vid" if page_specs[late_p]["kind"] == "video" else "Img"
            qa_plan[late_f] = f"P{late_p + 1} {kind_lbl}+"
        while len(qa_plan) < 6:
            cand = min(total_frames - 1, (len(qa_plan) * total_frames) // 7)
            if cand not in qa_plan:
                qa_plan[cand] = f"Frame {len(qa_plan) + 1}"
    else:
        sample_pages = sorted({int(round(k * (num_pages - 1) / 4.0)) for k in range(5)})
        for p_idx in sample_pages:
            mid_f = p_idx * frames_per_page + int(frames_per_page * 0.38)
            kind_lbl = "Vid" if page_specs[p_idx]["kind"] == "video" else "Img"
            qa_plan[mid_f] = f"P{p_idx + 1} {kind_lbl}"
        sl_f = frames_per_page - slide_frames // 2
        qa_plan[sl_f] = "Slide P1>2"

    qa_frames: list[tuple[int, float, str, np.ndarray]] = []
    frame_bytes_len = CANVAS_W * CANVAS_H * 3

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, shell=False)
    assert proc.stdin is not None
    try:
        for page_idx in range(num_pages):
            spec = page_specs[page_idx]
            pan_dir = 1 if (page_idx % 2 == 0) else -1

            vid_proc: subprocess.Popen[bytes] | None = None
            last_vid_f: np.ndarray = spec["first_frame"]
            if spec["kind"] == "video":
                vid_proc = open_video_page_stream(ffmpeg_bin, spec["path"], spec["focus"], frames_per_page)

            try:
                for local_f in range(frames_per_page):
                    f_idx = page_idx * frames_per_page + local_f
                    prog = local_f / max(1, frames_per_page - 1)

                    if spec["kind"] == "photo":
                        curr_photo = sample_ken_burns(spec["image"], prog, zoom_amount=0.032, pan_dir=pan_dir)
                    else:
                        assert vid_proc is not None and vid_proc.stdout is not None
                        raw_buf = vid_proc.stdout.read(frame_bytes_len)
                        if len(raw_buf) == frame_bytes_len:
                            arr_u8 = np.frombuffer(raw_buf, dtype=np.uint8).reshape((CANVAS_H, CANVAS_W, 3))
                            last_vid_f = polish_frame_array(arr_u8)
                        curr_photo = last_vid_f

                    curr_u8 = composite_page_frame(curr_photo, page_overlays[page_idx])

                    if page_idx < num_pages - 1 and local_f >= (frames_per_page - slide_frames):
                        slide_u = (local_f - (frames_per_page - slide_frames) + 1) / float(slide_frames)
                        next_idx = page_idx + 1
                        next_u8 = composite_page_frame(page_specs[next_idx]["first_frame"], page_overlays[next_idx])
                        frame_u8 = slide_horizontal(curr_u8, next_u8, slide_u)
                    else:
                        frame_u8 = curr_u8

                    proc.stdin.write(frame_u8.tobytes())
                    if f_idx in qa_plan:
                        qa_frames.append((f_idx, f_idx / FPS, qa_plan[f_idx], frame_u8.copy()))
            finally:
                if vid_proc is not None:
                    try:
                        if vid_proc.stdout:
                            vid_proc.stdout.close()
                        if vid_proc.stderr:
                            vid_proc.stderr.close()
                        vid_proc.wait(timeout=5)
                    except Exception:
                        try:
                            vid_proc.kill()
                        except Exception:
                            pass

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
            "photo_count": photo_count,
            "video_count": video_count,
            "media_count": len(src_items),
            "font_style": font_style,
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
