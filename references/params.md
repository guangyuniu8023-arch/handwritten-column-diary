# `handwritten-column-diary` 参数与配置说明

本文件规定 `scripts/render.py` 接受的完整 JSON 参数、页面节奏、颜色循环、错误码与内置字体授权。

## 1. JSON 字段规范

| 字段 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `photos` | `string[]` | 是 | — | 1～N 张照片的工作区相对路径（兼容单张 `photo` 字符串）。少于总页数时自动以错位焦点轮播。 |
| `entries` | `(string\|object)[]` | 否 | 内置柔和过渡句 | 亦兼容 `text` / `pages_text`。字符串格式 `"英文竖栏\|中文第一行\|中文第二行"`（英文可用 `/` 手动断行）；对象格式支持 `en`、`line1`、`line2`、`color`、`angle`、`x`、`y`。 |
| `pages` | `integer` | 否 | 匹配照片/文案数量（最多 11） | 显式指定总页数（范围 `1..20`）。 |
| `full_reel` | `boolean` | 否 | `false` | 设为 `true` 且未显式指定 `pages` 时，固定渲染 11 页（880 帧，29.333 秒）。 |
| `seconds_per_page` | `number` | 否 | `2.667` | 每页停留与滑出总时长（默认 80 帧 @ 30fps，对应范围 `1.0..6.0` 秒；亦支持整数 `frames_per_page`）。 |
| `slide_frames` | `integer` | 否 | `12` | 每页末尾五次平滑（quintic ease-in-out）横滑翻页帧数（范围 `6..frames_per_page//3`）。 |
| `font_style` | `string` | 否 | `"schoolbell"` | 英文手写竖栏字形：`"schoolbell"`（`Schoolbell-Regular.ttf`）或 `"indie"`（`IndieFlower-Regular.ttf`）。 |
| `focus` | `number[][]` | 否 | 自动错位焦点 | 可选每页裁切焦点 `[[fx, fy], ...]`（0～1 归一化）。 |
| `audio_mode` | `string` | 否 | `"reference"` | `"reference"` 优先使用 `bgm_path` 或随包参考音轨，无音轨文件时输出干净无声 MP4（`-an`）；`"mute"` 强制静音。 |
| `bgm_path` | `string` | 否 | `null` | 可选本地背景音乐工作区相对路径（支持 `.m4a` / `.mp3` / `.wav`）。 |

## 2. 默认色彩与倾角循环（还原 `a13` 视觉节奏）

- 默认亮色标记色板按页循环：`#fff078`（亮黄）、`#3b62ff`（钴蓝）、`#ffb280`（蜜桃橘）、`#ff6b9d`（玫粉）、`#29ff82`（薄荷绿）、`#a5bdff`（淡紫蓝）、`#ffe815`、`#ff9ec6`、`#5ce1e6`、`#ff9e64`、`#b8f28c`。
- 默认倾角在 `-10°` 至 `+10.5°` 之间交替变化，均可在条目对象中用 `color`、`angle`、`x`、`y` 单独微调。

## 3. CLI 调用与 stdout 返回

```text
python3 '<包路径>/scripts/render.py' --out 'work_diary' --config-json '{"photos":["inputs/p1.jpg","inputs/p2.jpg"],"entries":["QUIET / AVENUE / BELOW|窗框里的长街|阴天也有温柔秩序"]}'
```

成功时 `stdout` 返回单行 JSON，核心路径为：
- 最终唯一视频：`artifact.relative_path`（`outputs/final.mp4`，`810×1080`，`30fps`，H.264 `yuv420p`）
- 私下质检图：`qa.keyframes_relative_path`（`work/qa_keyframes.png`，2×3 六帧联系表）

## 4. 错误码与随包字体许可

- `MISSING_PHOTOS` / `FILE_NOT_FOUND` / `INVALID_PHOTO` / `REMOTE_URL_FORBIDDEN`：检查照片投放与工作区相对路径。
- `INVALID_JSON` / `INVALID_CONFIG`：核对 `--config-json` 合法 JSON 语法。
- `FFMPEG_NOT_FOUND` / `FFMPEG_ENCODE_FAILED`：确认沙箱 `ffmpeg` 与可选音频文件格式有效。
- 随包字体 `assets/fonts/Schoolbell-Regular.ttf`、`assets/fonts/IndieFlower-Regular.ttf`、`assets/fonts/NotoSansSC-Bold.ttf` 均采用 SIL Open Font License 1.1（完整授权见 `assets/fonts/OFL.txt`）。
