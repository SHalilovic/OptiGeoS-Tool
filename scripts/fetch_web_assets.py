# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Download the web libraries of the maps into ``gui/resources/web`` (batch T3).

The four web maps of the app (project map, System configuration, Project location window,
"Borehole layout") are folium pages.  folium links Leaflet, jQuery, Bootstrap, the
awesome-markers plug-in and Font Awesome from public CDNs, and the System configuration
adds Leaflet-Geoman; without internet those pages stayed empty.  The app now loads them
from ``gui/resources/web/<library>-<version>/`` (:mod:`gui.core.web_assets`).  This script
fetches exactly those files from their pinned URLs and checks each against the SHA-256 in
:data:`MANIFEST`; only when every file matches are they copied into the folder (byte for
byte; ``.gitattributes`` keeps git from changing their line endings).  Nothing downloaded is
executed here.  ``NOTICE.txt`` in that folder (written by hand) names each library, its
version, source and licence.

    python scripts/fetch_web_assets.py [--work DIR] [--user-agent TEXT]
    python scripts/fetch_web_assets.py --check

``--work`` keeps the downloads in ``DIR`` (default: a temporary folder that is removed);
``--check`` downloads nothing and verifies the files in ``gui/resources/web`` (exit code 1
when one is missing or differs).  To update a library: change its version, URLs and hashes
here and in :data:`gui.core.web_assets.FOLIUM_LOCAL` / ``GEOMAN_JS`` / ``GEOMAN_CSS``, run
the script, update ``NOTICE.txt``.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSET_DIR = os.path.join(ROOT, "gui", "resources", "web")
USER_AGENT = "OptiGeoS-BHE-Planning-Tool/1.0 (asset download script)"
TIMEOUT_S = 60

_LEAFLET = "https://cdn.jsdelivr.net/npm/leaflet@1.9.3"
_BOOTSTRAP = "https://cdn.jsdelivr.net/npm/bootstrap@5.2.2"
_MARKERS = "https://cdnjs.cloudflare.com/ajax/libs/Leaflet.awesome-markers/2.0.2"
_FONTAWESOME = "https://cdn.jsdelivr.net/npm/@fortawesome/fontawesome-free@6.2.0"
_FOLIUM = "https://raw.githubusercontent.com/python-visualization/folium/v0.20.0"
_GEOMAN = "https://unpkg.com/@geoman-io/leaflet-geoman-free@2.17.0"

#: (path in gui/resources/web, source URL, SHA-256 of the file)
MANIFEST = (
    ("leaflet-1.9.3/leaflet.js", f"{_LEAFLET}/dist/leaflet.js",
     "5819285cec137b229c94e1ee5ad73e8b6b84345a4367d60f75fe477fe0fb7b03"),
    ("leaflet-1.9.3/leaflet.css", f"{_LEAFLET}/dist/leaflet.css",
     "90b693d86392a4779c861b28cf307e7e59c3fb35328c4d8b95f58f814d38c722"),
    ("leaflet-1.9.3/images/layers.png", f"{_LEAFLET}/dist/images/layers.png",
     "1dbbe9d028e292f36fcba8f8b3a28d5e8932754fc2215b9ac69e4cdecf5107c6"),
    ("leaflet-1.9.3/images/layers-2x.png", f"{_LEAFLET}/dist/images/layers-2x.png",
     "066daca850d8ffbef007af00b06eac0015728dee279c51f3cb6c716df7c42edf"),
    ("leaflet-1.9.3/images/marker-icon.png", f"{_LEAFLET}/dist/images/marker-icon.png",
     "574c3a5cca85f4114085b6841596d62f00d7c892c7b03f28cbfa301deb1dc437"),
    ("leaflet-1.9.3/images/marker-icon-2x.png", f"{_LEAFLET}/dist/images/marker-icon-2x.png",
     "00179c4c1ee830d3a108412ae0d294f55776cfeb085c60129a39aa6fc4ae2528"),
    ("leaflet-1.9.3/images/marker-shadow.png", f"{_LEAFLET}/dist/images/marker-shadow.png",
     "264f5c640339f042dd729062cfc04c17f8ea0f29882b538e3848ed8f10edb4da"),
    ("leaflet-1.9.3/LICENSE", f"{_LEAFLET}/LICENSE",
     "97c194191510b19c72d25094922821a888d5d9bafb909ea7a38c9bf5b6c40a08"),
    ("jquery-3.7.1/jquery-3.7.1.min.js", "https://code.jquery.com/jquery-3.7.1.min.js",
     "fc9a93dd241f6b045cbff0481cf4e1901becd0e12fb45166a8f17f95823f0b1a"),
    ("jquery-3.7.1/LICENSE.txt", "https://cdn.jsdelivr.net/npm/jquery@3.7.1/LICENSE.txt",
     "d4db9ebe6f29f5168eac45ad713f055623ac5d0dcd5ba92da23d650ae012020d"),
    ("bootstrap-5.2.2/js/bootstrap.bundle.min.js", f"{_BOOTSTRAP}/dist/js/bootstrap.bundle.min.js",
     "c4b2394a30fa0e4a23c6b308541353e20872a6fd765ed8fb70e6b402029deb00"),
    ("bootstrap-5.2.2/css/bootstrap.min.css", f"{_BOOTSTRAP}/dist/css/bootstrap.min.css",
     "2143941c03dacda8b4f1016ced6e0c6f34e5c04585a3bcffe33c3c626c448a4a"),
    ("bootstrap-5.2.2/LICENSE", f"{_BOOTSTRAP}/LICENSE",
     "53d2513c8df48a817d70537cc906b8e9c7bf2513328ff66847894773e615b37e"),
    ("leaflet.awesome-markers-2.0.2/leaflet.awesome-markers.js",
     f"{_MARKERS}/leaflet.awesome-markers.js",
     "8b0382d98ee76b3706729ebfb2c088b99be258aa30f6054de67b527602348d07"),
    ("leaflet.awesome-markers-2.0.2/leaflet.awesome-markers.css",
     f"{_MARKERS}/leaflet.awesome-markers.css",
     "105a45c816eeb6d509b68a1c633b019c444f59e7b6258cf8727e679140635b40"),
    ("leaflet.awesome-markers-2.0.2/images/markers-soft.png", f"{_MARKERS}/images/markers-soft.png",
     "5599e53a50fef90f4afc5104dc085ac50ae3bb7ed5472d6598d2103780e6a237"),
    ("leaflet.awesome-markers-2.0.2/images/markers-soft@2x.png",
     f"{_MARKERS}/images/markers-soft@2x.png",
     "add594ef1def7cb88797526b7a41b3a2ce60284cd1235e811305b36779f21e5c"),
    ("leaflet.awesome-markers-2.0.2/images/markers-shadow.png",
     f"{_MARKERS}/images/markers-shadow.png",
     "1159e47a3dcfe16dc6c421cc9d46db607364f4b51855d50cb46fd23f084e7baa"),
    ("leaflet.awesome-markers-2.0.2/images/markers-shadow@2x.png",
     f"{_MARKERS}/images/markers-shadow@2x.png",
     "78a93823e3f74accd4eb58c4b74de577c3918bedb73148eedca085faab9703ab"),
    ("leaflet.awesome-markers-2.0.2/LICENSE",
     "https://raw.githubusercontent.com/lvoogdt/Leaflet.awesome-markers/v2.0.2/LICENSE",
     "eb9cb7abfd51b3d60a390ab572488738cf0278ae974fa06df0201909d1ce6dd6"),
    ("fontawesome-free-6.2.0/css/all.min.css", f"{_FONTAWESOME}/css/all.min.css",
     "01b035efb5dfa529c512f82962ed633328222da6f33c224244806d4798c67349"),
    ("fontawesome-free-6.2.0/webfonts/fa-brands-400.woff2",
     f"{_FONTAWESOME}/webfonts/fa-brands-400.woff2",
     "3fe890d088ecf0cc9bc1b9069201e52972dbad6237865524090e15982d0de718"),
    ("fontawesome-free-6.2.0/webfonts/fa-brands-400.ttf",
     f"{_FONTAWESOME}/webfonts/fa-brands-400.ttf",
     "c7ae37d35b8edd322f5c85b8f54f8cb76f5e8446581ae20da5e7e3a9bdee900b"),
    ("fontawesome-free-6.2.0/webfonts/fa-regular-400.woff2",
     f"{_FONTAWESOME}/webfonts/fa-regular-400.woff2",
     "fe69d94841462d397faeff253ee09a6dc7941be931f942a55e6b9def8f3b048d"),
    ("fontawesome-free-6.2.0/webfonts/fa-regular-400.ttf",
     f"{_FONTAWESOME}/webfonts/fa-regular-400.ttf",
     "fdc1f7533021117d87697715eac26ba3d4eef9225c7eedbbfb1b0d0cfff0ab8c"),
    ("fontawesome-free-6.2.0/webfonts/fa-solid-900.woff2",
     f"{_FONTAWESOME}/webfonts/fa-solid-900.woff2",
     "d27bc752105c079f8a516e9142406a9fc12cbb409f9bf8681f2ddfe0360b52a6"),
    ("fontawesome-free-6.2.0/webfonts/fa-solid-900.ttf",
     f"{_FONTAWESOME}/webfonts/fa-solid-900.ttf",
     "6d53c706f3b7178ccfc82c94d3fc7968828dacd351717f27c757a65cfd853147"),
    ("fontawesome-free-6.2.0/webfonts/fa-v4compatibility.woff2",
     f"{_FONTAWESOME}/webfonts/fa-v4compatibility.woff2",
     "7d1c2ce5f34e1b3567536e8d3039c6c34f8257742982c5ff5a5b47a82e5a67d7"),
    ("fontawesome-free-6.2.0/webfonts/fa-v4compatibility.ttf",
     f"{_FONTAWESOME}/webfonts/fa-v4compatibility.ttf",
     "4d73f280597014ae892270cee177513ad329955de91ad9d2a45a1f5760a32ffa"),
    ("fontawesome-free-6.2.0/LICENSE.txt", f"{_FONTAWESOME}/LICENSE.txt",
     "de784a808496d49f5f80dd9d1d6e9a51cff712cfbc339e7c25155631ae3cdb5d"),
    ("folium-0.20.0/leaflet.awesome.rotate.css",
     f"{_FOLIUM}/folium/templates/leaflet.awesome.rotate.css",
     "d5501eae37287555b79483f75a3b6c9f0acb24b92ee20c0836b0997baf8fdfb6"),
    ("folium-0.20.0/LICENSE.txt", f"{_FOLIUM}/LICENSE.txt",
     "761356977769ad0cd10cfb3358232eb2440f6e74330e7a66915683b1d637bca3"),
    ("leaflet-geoman-free-2.17.0/leaflet-geoman.js", f"{_GEOMAN}/dist/leaflet-geoman.js",
     "a57ef4f87153a2fc0cb7a12bf43e1a4e282a01336af02cff6d8f198f70c7eba8"),
    ("leaflet-geoman-free-2.17.0/leaflet-geoman.css", f"{_GEOMAN}/dist/leaflet-geoman.css",
     "13e1aa16cf38534fbff7545b74b64c3e84ca171820d882c308c69b76884a4be2"),
    ("leaflet-geoman-free-2.17.0/LICENSE", f"{_GEOMAN}/LICENSE",
     "b8f81bc43788014a8be76982feb763d554b5b5218a1797fe4bedffd4df22e067"),
)


def sha256_of(path: str) -> str:
    """The SHA-256 of a file (hex)."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def _local(folder: str, rel: str) -> str:
    return os.path.join(folder, *rel.split("/"))


def check_folder(folder: str = ASSET_DIR) -> list:
    """The problems of ``folder`` against :data:`MANIFEST` (``[]``: every file is there
    and has its SHA-256)."""
    problems = []
    for rel, _url, expected in MANIFEST:
        path = _local(folder, rel)
        if not os.path.isfile(path):
            problems.append(f"missing: {rel}")
        elif sha256_of(path) != expected:
            problems.append(f"differs: {rel}")
    return problems


def download(work: str, user_agent: str = USER_AGENT) -> list:
    """Download every file of :data:`MANIFEST` into ``work``; the problems (``[]``: all
    arrived with their SHA-256)."""
    problems = []
    for rel, url, expected in MANIFEST:
        target = _local(work, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": user_agent})
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as reply:
                data = reply.read()
        except OSError as error:  # URLError and HTTPError are OSErrors
            problems.append(f"{rel}: {url}: {error}")
            continue
        with open(target, "wb") as handle:
            handle.write(data)
        got = hashlib.sha256(data).hexdigest()
        if got != expected:
            problems.append(f"{rel}: SHA-256 {got} instead of {expected} ({url})")
        else:
            print(f"ok  {rel} ({len(data):,} bytes)")
    return problems


def install(work: str, folder: str = ASSET_DIR) -> None:
    """Copy the verified files from ``work`` into ``folder`` (byte for byte)."""
    for rel, _url, _sha in MANIFEST:
        target = _local(folder, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(_local(work, rel), target)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--work", help="keep the downloads in this folder")
    parser.add_argument("--check", action="store_true",
                        help="verify gui/resources/web, download nothing")
    parser.add_argument("--user-agent", default=USER_AGENT, help="User-Agent of the requests")
    args = parser.parse_args(argv)

    if args.check:
        problems = check_folder()
        for line in problems:
            print(line)
        print(f"{len(MANIFEST) - len(problems)} of {len(MANIFEST)} files verified in {ASSET_DIR}")
        return 1 if problems else 0

    work = os.path.abspath(args.work) if args.work else tempfile.mkdtemp(prefix="optigeos_web_")
    try:
        problems = download(work, args.user_agent)
        if problems:
            for line in problems:
                print("FAIL", line)
            print("nothing copied: fix the URLs or hashes above first")
            return 1
        install(work)
        print(f"{len(MANIFEST)} files copied into {ASSET_DIR}")
        return 0
    finally:
        if not args.work:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
