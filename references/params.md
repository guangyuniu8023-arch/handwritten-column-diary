# `handwritten-column-diary` 参数与配置说明

本文件规定 `scripts/render.py` 接受的完整 JSON 参数、图片/视频混传规范、手写字体选项、错误码与随包字体授权。

## 1. 媒体类型与数量规则

- **支持图片 + 视频片段混传，不限数量（1～N 均可）**：`photos`（或等价别名 `media`）可自由混合 `.jpg/.jpeg/.png/.webp` 图片与 `.mp4/.mov/.webm/.mkv/.m4v/.avi` 视频片段。
- 静态照片自动配柔和 Ken Burns 推镜；视频片段经 `ffmpeg` 直接解码实景 30fps 动态帧（若短于单页时长自动无缝循环）。
- 默认总页数等于上传素材与文案的较大数量（不截断上限）。

## 2. JSON 字段规范

| 字段 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `photos` / `media` | `string[]` | 是 | — | 1～N 个图片或视频片段的工作区相对路径（兼容单文件 `photo` / `video` / `source`）。 |
| `entries` | `(string\|object)[]` | 否 | 柔和中文默认句 | 亦兼容 `text` / `pages_text`。字符串格式 `"主栏手写短诗（用 / 分 4～6 行）\|底部第一行\|底部第二行"`；对象格式支持 `column`（兼容 `cn`/`title`/`en`）、`line1`、`line2`、`color`、`angle`、`x`、`y`。 |
| `pages` | `integer` | 否 | 匹配素材/文案数 | 显式指定总页数（任意正整数 `>= 1`）。 |
| `full_reel` | `boolean` | 否 | `false` | 设为 `true` 且未显式指定 `pages` 时，至少渲染 11 页（若素材多于 11 则按实际素材数渲染）。 |
| `seconds_per_page` | `number` | 否 | `2.667` | 每页停留与滑出总时长（默认 80 帧 @ 30fps；亦支持整数 `frames_per_page`，范围 `30..240`）。 |
| `slide_frames` | `integer` | 否 | `12` | 每页末尾五次平滑（quintic ease-in-out）横滑翻页帧数（范围 `6..frames_per_page//3`）。 |
| `font_style` | `string` | 否 | `"kuaile"` | 手写竖栏字形：中文支持 `"kuaile"`（`ZCOOLKuaiLe-Regular.ttf`，马克笔俏皮手写）与 `"longcang"`（`LongCang-Regular.ttf`，毛笔手写体）；英文条目默认使用 `"amatic"`（`AmaticSC-Bold.ttf`，瘦高全大写马克笔手写体），亦可选 `"schoolbell"` 与 `"indie"`。 |
| `focus` | `number[][]` | 否 | 自动错位焦点 | 可选每页裁切焦点 `[[fx, fy], ...]`（0～1 归一化）。 |
| `audio_mode` | `string` | 否 | `"reference"` | `"reference"` 优先使用 `bgm_path` 或随包参考音轨，无音轨文件时输出干净无声 MP4（`-an`）；`"mute"` 强制静音。 |
| `bgm_path` | `string` | 否 | `null` | 可选本地背景音乐工作区相对路径（支持 `.m4a` / `.mp3` / `.wav`）。 |

## 3. 默认色彩与防裁边安全框

- 默认亮色标记色板按页循环：`#fff078`（亮黄）、`#3a6bff`（钴蓝）、`#ff9e5e`（蜜桃橘）、`#ff69a8`（玫粉）、`#3dff9a`（薄荷绿）、`#9fc2ff`（淡紫蓝）等。
- 旋转后的竖栏精确计算真实包围盒 `(rot_w, rot_h)` 并严格钳位至 `[46, W-46]` × `[64, H-178]` 安全区内，超出时自动等比微缩，确保 **100% 零裁边**。

## 4. CLI 调用与 stdout 返回

```text
python3 '<包路径>/scripts/render.py' --out 'work_diary' --config-json '{"photos":["inputs/city.jpg","inputs/clip.mp4"],"entries":["黑色窗格 / 把长街 / 框进 / 阴天里|高楼窗外的街道|阴天也有温柔秩序"]}'
```

成功时 `stdout` 返回单行 JSON：
- 最终唯一视频：`artifact.relative_path`（`outputs/final.mp4`，`810×1080`，`30fps`，H.264 `yuv420p`）
- 私下质检图：`qa.keyframes_relative_path`（`work/qa_keyframes.png`，2×3 六帧联系表）

## 5. 错误码与随包字体许可

- `MISSING_MEDIA` / `FILE_NOT_FOUND` / `INVALID_PHOTO` / `INVALID_VIDEO` / `REMOTE_URL_FORBIDDEN`：检查素材投放与工作区相对路径。
- `INVALID_JSON` / `INVALID_CONFIG`：核对 `--config-json` 合法 JSON 语法。
- `FFMPEG_NOT_FOUND` / `FFMPEG_ENCODE_FAILED`：确认沙箱 `ffmpeg` 与可选音频文件格式有效。
- 随包字体 `ZCOOLKuaiLe-Regular.ttf`、`LongCang-Regular.ttf`、`NotoSansSC-Bold.ttf`、`AmaticSC-Bold.ttf`、`Schoolbell-Regular.ttf`、`IndieFlower-Regular.ttf` 均采用 SIL Open Font License 1.1（完整授权见 `assets/fonts/OFL.txt`）。
