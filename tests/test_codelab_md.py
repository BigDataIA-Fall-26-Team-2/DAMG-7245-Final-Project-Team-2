"""scripts/codelab_md.py: Google Docs Markdown export -> claat Markdown for the final Codelab."""
import base64
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("codelab_md", Path(__file__).resolve().parents[1] / "scripts" / "codelab_md.py")
codelab_md = importlib.util.module_from_spec(spec)
spec.loader.exec_module(codelab_md)

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode()
DOC = f"""# **Read the Loans: Final**

| Summary | Final delivery |
| :---- | :---- |
| URL | read-the-loans-final |
| Category | Big Data |
| Environment | Web |
| Status | Draft |
| Feedback Link | [https\\://github.com/org/repo/issues](https://github.com/org/repo/issues) |
| Author | A, B |

# Overview

Duration: 2

See [https\\://example.com](https://example.com).

![Architecture][image1]

# Evaluation

Duration: 4

Text.

[image1]: <data:image/png;base64,{PNG}>
"""


def test_header_becomes_claat_metadata_and_sections_become_steps(tmp_path):
    text, images = codelab_md.convert(DOC, tmp_path, "final-codelab-img")
    assert text.startswith("summary: Final delivery\nid: read-the-loans-final\ncategories: Big Data\n"
                           "environments: Web\nstatus: Draft\nfeedback link: https://github.com/org/repo/issues\n"
                           "authors: A, B\n\n# Read the Loans: Final\n\n## Overview\n\nDuration: 2\n")
    assert "\n## Evaluation\n\nDuration: 4\n" in text
    assert "https\\:" not in text and "[https://example.com](https://example.com)" in text


def test_embedded_images_are_extracted_and_linked(tmp_path):
    text, images = codelab_md.convert(DOC, tmp_path, "final-codelab-img")
    assert "![Architecture](final-codelab-img/image1.png)" in text
    assert images == {"image1.png": b"\x89PNG\r\n\x1a\nfake"}
    assert "data:image" not in text


def test_main_writes_the_markdown_and_images(tmp_path):
    src, out = tmp_path / "doc.md", tmp_path / "final-codelab.md"
    src.write_text(DOC, encoding="utf-8")
    codelab_md.main([str(src), str(out)])
    assert out.read_text(encoding="utf-8").count("\n## ") == 2
    assert (tmp_path / "final-codelab-img" / "image1.png").read_bytes() == b"\x89PNG\r\n\x1a\nfake"
