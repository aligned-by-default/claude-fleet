"""Build the GitHub Pages site into docs/: live console (talks to the public backend) + replay site.

Usage: build_pages.py wss://HOST/ws
Run tools/build_replay.py first (docs/replay is a copy of site/replay).
"""
import shutil
import time
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs"
backend = sys.argv[1]

if OUT.exists():
    shutil.rmtree(OUT)
shutil.copytree(ROOT / "site" / "replay", OUT / "replay")
(OUT / "replay" / "page.html").unlink()
LIVE = OUT / "live"
LIVE.mkdir(parents=True)
for f in ("viewer.js", "chatlog.js"):
    shutil.copy(ROOT / "web" / f, LIVE / f)
page = (ROOT / "web" / "index.html").read_text()
# ?v=<build> so a browser never pairs a cached model with a newer mesh file (or vice versa)
V = time.strftime("%Y%m%d%H%M%S")


def sub(old: str, new: str):
    """Every rewrite must match: a silent miss would publish a page that 404s its assets."""
    global page
    assert old in page, f"build_pages: web/index.html no longer contains {old!r}"
    page = page.replace(old, new)


sub("./static/viewer.js", f"./viewer.js?v={V}")
sub("./static/chatlog.js", f"./chatlog.js?v={V}")
# the environment map is shared with the replay build (RGBE packed in a PNG), not a second copy
sub("hdrUrl: 'static/env.hdr'", "hdrUrl: '../replay/env_rgbe.png'")
sub("window.FLEET_BACKEND = null;", f"window.FLEET_BACKEND = {backend!r};")
# models and meshes are served statically from the replay build
sub("fetch('models/' + id + '.json')", f"fetch('../replay/models/' + id + '.json?v={V}')")
sub("await (await fetch(m.meshFile)).json()", f"await (await fetch('../replay/' + m.meshFile + '?v={V}')).json()")
sub('href="replay/"', 'href="../replay/"')
sub('href="writeup/"', 'href="../"')
sub('<a class="s-top" href="./"', '<a class="s-top" href="../"')
(LIVE / "index.html").write_text(page)
(OUT / ".nojekyll").write_text("")
# the site root is the write-up (Parts 1-3); /writeup/ forwards there for links already shared
shutil.copy(ROOT / "writeup" / "index.html", OUT / "index.html")
if (ROOT / "writeup" / "media").exists():
    shutil.copytree(ROOT / "writeup" / "media", OUT / "media")
(OUT / "writeup").mkdir()
(OUT / "writeup" / "index.html").write_text('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=../">'
                                            '<link rel="canonical" href="../"><a href="../">Claude Goals write-up</a>')
total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
print(f"docs/ built for {backend}: {total / 1e6:.1f} MB")
