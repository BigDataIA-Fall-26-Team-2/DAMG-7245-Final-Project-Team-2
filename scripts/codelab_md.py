"""Convert a Google Docs "Download > Markdown" export of the final Codelab into claat Markdown.

    python scripts/codelab_md.py "<downloaded>.md" docs/final-codelab.md
    claat export -o docs docs/final-codelab.md        # writes docs/read-the-loans-final/

- The header table (Summary, URL, Category, Environment, Status, Feedback Link, Author) becomes
  claat's metadata lines; URL becomes the codelab id.
- The bold title stays one "# Title"; every other top-level "# Section" becomes a "## Step".
  "Duration: N" lines are kept as they are (claat reads minutes).
- Google's escaped links ("https\\://") are unescaped.
- Embedded images ("![alt][image1]" with "[image1]: <data:image/png;base64,...>") are written to
  docs/final-codelab-img/ and linked from there; claat copies them into <id>/img/.
"""
import base64
import re
import sys
from pathlib import Path

FIELDS = {"summary": "summary", "url": "id", "category": "categories", "environment": "environments",
          "status": "status", "feedback link": "feedback link", "author": "authors"}
IMAGE_DEF = re.compile(r"^\[(image\d+)\]:\s*<data:image/(png|jpe?g|gif|webp);base64,([A-Za-z0-9+/=\s]+)>\s*$", re.M)
IMAGE_USE = re.compile(r"!\[([^\]]*)\]\[(image\d+)\]")
LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)]+)\)")


def _cell(text: str) -> str:
    text = text.strip().replace("\\:", ":")
    link = LINK.fullmatch(text)
    return link.group(2) if link else text.strip("* ")


def convert(source: str, image_dir: Path, image_prefix: str) -> tuple[str, dict[str, bytes]]:
    """Returns the claat Markdown and the images to write ({file name: bytes})."""
    images = {}
    for name, kind, data in IMAGE_DEF.findall(source):
        images[name] = (f"{name}.{'jpg' if kind.startswith('jp') else kind}", base64.b64decode(re.sub(r"\s", "", data)))
    source = IMAGE_DEF.sub("", source)
    source = IMAGE_USE.sub(lambda m: f"![{m.group(1) or m.group(2)}]({image_prefix}/{images[m.group(2)][0]})"
                           if m.group(2) in images else m.group(0), source)

    lines = source.replace("\\:", ":").splitlines()
    title_at = next(i for i, line in enumerate(lines) if line.startswith("# "))
    title = lines[title_at][2:].strip().strip("*").strip()
    meta, body_at = {}, title_at + 1
    for i in range(title_at + 1, len(lines)):
        line = lines[i].strip()
        if line.startswith("# "):
            body_at = i
            break
        cells = [c for c in line.strip("|").split("|")] if line.startswith("|") else []
        if len(cells) >= 2 and not set(cells[0].strip()) <= set(":- "):
            key = cells[0].strip().strip("*").lower()
            if key in FIELDS:
                meta[FIELDS[key]] = _cell(cells[1])
    if "id" not in meta:
        raise ValueError("the header table has no URL row, so the codelab has no id")

    body = ["## " + line[2:].strip() if line.startswith("# ") else line for line in lines[body_at:]]
    header = [f"{field}: {meta[field]}" for field in
              ("summary", "id", "categories", "environments", "status", "feedback link", "authors") if field in meta]
    text = "\n".join(header + ["", f"# {title}", ""] + body).rstrip() + "\n"
    return re.sub(r"\n{3,}", "\n\n", text), dict(images.values())


def main(argv=None):
    src, out = (Path(p) for p in (argv or sys.argv[1:]))
    image_dir = out.parent / (out.stem + "-img")
    text, images = convert(src.read_text(encoding="utf-8"), image_dir, image_dir.name)
    if images:
        image_dir.mkdir(exist_ok=True)
        for name, data in images.items():
            (image_dir / name).write_bytes(data)
    out.write_text(text, encoding="utf-8")
    print(f"wrote {out} ({text.count(chr(10) + '## ')} steps, {len(images)} images)")


if __name__ == "__main__":
    main()
