from __future__ import annotations

import argparse
import json

from tiktokvideogen.generator import GenerateOptions, generate_video


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument('--category', default='test')
    p.add_argument('--music-id', default='random')
    p.add_argument('--intro-id', default='random')
    p.add_argument('--hook-text', default='Wallpapers You Will\\nDie For')
    p.add_argument('--edition-text', default='Football edition')
    p.add_argument('--hook-font-size', type=int, default=84)
    p.add_argument('--edition-font-size', type=int, default=72)
    p.add_argument('--stroke-width', type=int, default=8)
    return p.parse_args()


def main() -> None:
    a = parse_args()
    out = generate_video(
        GenerateOptions(
            category=a.category,
            music_id=a.music_id,
            intro_id=a.intro_id,
            hook_text=a.hook_text,
            edition_text=a.edition_text,
            hook_font_size=a.hook_font_size,
            edition_font_size=a.edition_font_size,
            stroke_width=a.stroke_width,
        )
    )
    print(json.dumps({'output_path': str(out)}))


if __name__ == '__main__':
    main()
