# handwritten-column-diary (在碎片生活里埋藏不芽的甜)

In-app Agent skill: horizontal-sliding multi-photo diary video with tilted vivid handwritten English columns and delicate two-line bottom subtitles (`a13`, 810×1080 @ 30fps H.264 MP4).

- **Effect ID**: `b5-a13`
- **Output**: MP4 810×1080 @ 30fps (default matches photo count up to 11 pages, or 11 pages × 2.67s = 29.33s with `full_reel: true`)
- **In-App Compliant**: 100% offline deterministic rendering (Python stdlib + Pillow + NumPy + ffmpeg), bundled OFL fonts, clean silent MP4 when no BGM is supplied, zero external APIs or runtime downloads.

## Quick Usage

See [SKILL.md](SKILL.md) for the full in-app execution contract and [references/params.md](references/params.md) for all JSON parameters.

```bash
python3 scripts/render.py --out work_diary --config-json '{"photos":["inputs/p1.jpg","inputs/p2.jpg"],"entries":["WINDOW / TO THE / QUIET / AVENUE|窗框里的长街|阴天也有温柔秩序"]}'
```

## License

MIT (see [LICENSE](LICENSE); bundled fonts licensed under SIL OFL 1.1 in `assets/fonts/OFL.txt`).
