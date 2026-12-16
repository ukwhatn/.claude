"""デッキの index.html を、外部のファイルを読まない1つの HTML にまとめる。再実行できる。

    uv run --with pillow python3 html_single.py <デッキのディレクトリ>/index.html <出力先>.html

- CSS と JavaScript は埋め込む
- 画像は投影に足りる大きさ（長辺 1600px）に縮めて data URI にする。透過のある画像は PNG、それ以外は JPEG
- 書体（@fontsource の分割ファイル）は、デッキで使う文字を含む分割ファイルの woff2 だけを data URI で埋め込む
- 外部を参照する指定がマークアップに残ったら、出力せずに終了コード 1 を返す
"""

import base64
import io
import re
import sys
from pathlib import Path

from PIL import Image

MAX_SIDE = 1600
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp")


def data_uri_image(path: Path) -> str:
    if path.suffix.lower() == ".svg":
        return f"data:image/svg+xml;base64,{base64.b64encode(path.read_bytes()).decode()}"
    im = Image.open(path)
    has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
    if max(im.size) > MAX_SIDE:
        im.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    if has_alpha:
        im.convert("RGBA").save(buf, format="PNG", optimize=True)
        mime = "image/png"
    else:
        im.convert("RGB").save(buf, format="JPEG", quality=85, optimize=True)
        mime = "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(buf.getvalue()).decode()}"


def parse_ranges(spec: str):
    out = []
    for part in spec.split(","):
        part = part.strip().removeprefix("U+").removeprefix("u+")
        a, _, b = part.partition("-")
        out.append((int(a, 16), int(b or a, 16)))
    return out


def font_css(css_path: Path, used: set[int]) -> tuple[str, int]:
    css = css_path.read_text(encoding="utf-8")
    kept = []
    for block in re.findall(r"@font-face\s*{[^}]*}", css):
        m = re.search(r"unicode-range:\s*([^;]+);", block)
        ranges = parse_ranges(m.group(1)) if m else [(0, 0x10FFFF)]
        if not any(lo <= c <= hi for c in used for lo, hi in ranges):
            continue
        woff2 = re.search(r"url\(\./files/([^)]+\.woff2)\)", block).group(1)
        data = (css_path.parent / "files" / woff2).read_bytes()
        uri = f"data:font/woff2;base64,{base64.b64encode(data).decode()}"
        kept.append(re.sub(r"src:[^;]+;", f"src: url({uri}) format('woff2');", block))
    return "\n".join(kept), len(kept)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    here = src.parent
    html = src.read_text(encoding="utf-8")

    # 書体を選ぶ文字: index.html と、デッキの JS（frames.js など。node_modules の外）にある文字すべて。
    # frames の経路では画面の文字が JS の中にあるため、マークアップだけでは足りない
    local_js = [here / s for s in re.findall(r'<script src="([^"]+)"', html) if "node_modules" not in s]
    text = html + "".join(p.read_text(encoding="utf-8") for p in local_js if p.exists())
    used = {ord(ch) for ch in text if not ch.isspace()} | {ord(" ")}

    def inline_link(m):
        path = here / m.group(1)
        if "@fontsource" in m.group(1):
            css, n = font_css(path, used)
            print(f"font {m.group(1)}: {n} 分割ファイル")
            return f"<style>\n{css}\n</style>"
        return f"<style>\n{path.read_text(encoding='utf-8')}\n</style>"

    html = re.sub(r'<link rel="stylesheet" href="([^"]+)"\s*/?>', inline_link, html)

    def inline_script(m):
        js = (here / m.group(1)).read_text(encoding="utf-8").replace("</script", "<\\/script")
        return f"<script>\n{js}\n</script>"

    html = re.sub(r'<script src="([^"]+)"></script>', inline_script, html)

    cache: dict[str, str] = {}

    def uri(rel: str, whole: str) -> str:
        path = here / rel
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXT + (".svg",):
            return whole
        if rel not in cache:
            cache[rel] = data_uri_image(path)
        return cache[rel]

    # 画像の参照は、埋め込んだ JS の文字列の中（frames.js の src="..."）も置き換える
    html = re.sub(
        r'(src|data-background-image)="(?!data:|https?:|#)([^"$]+)"',
        lambda m: f'{m.group(1)}="{uri(m.group(2), m.group(2))}"',
        html,
    )
    html = re.sub(r"url\((?!data:|https?:|#)([^)$]+)\)", lambda m: f"url({uri(m.group(1), m.group(1))})", html)

    markup = re.sub(r"<script>.*?</script>", "", html, flags=re.S)
    leftovers = re.findall(r'(?:src|href|data-background-image)="(?!data:|#)[^"]+"|url\((?!data:|#)[^)]+\)', markup)
    if leftovers:
        print("外部参照が残っています:", leftovers[:5], file=sys.stderr)
        return 1

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"images: {len(cache)} 件、出力: {out}（{out.stat().st_size / 1e6:.1f} MB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
