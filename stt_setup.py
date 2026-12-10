"""
stt_setup.py — download the offline speech-to-text models once, while online.

    pip install vosk          # the recognizer (small wheel, no compiler needed)
    python3 stt_setup.py      # ~80 MB: Indian English + Hindi Vosk models -> models/vosk/
    python3 stt_setup.py --check

Models come from the official Vosk list https://alphacephei.com/vosk/models (Apache 2.0).
There is no Punjabi model there, so Punjabi voice input offline is not possible with Vosk.
models/ is in .gitignore; nothing is committed.
"""

import argparse
import os
import shutil
import sys
import tempfile
import zipfile

import requests

import stt_server


def download(name, dest_dir):
    url = stt_server.MODEL_URL.format(name=name)
    target = os.path.join(dest_dir, name)
    if stt_server._model_present(target):
        print(f"  {name}: already there")
        return True
    os.makedirs(dest_dir, exist_ok=True)
    print(f"  {name}: downloading {url}")
    with tempfile.TemporaryDirectory() as tmp:
        zpath = os.path.join(tmp, name + ".zip")
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            with open(zpath, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
                    got += len(chunk)
                    if total:
                        print(f"\r    {got >> 20} / {total >> 20} MB", end="", flush=True)
        print()
        out = os.path.join(tmp, "x")
        with zipfile.ZipFile(zpath) as z:
            root = os.path.realpath(out)
            for m in z.namelist():  # refuse paths that would escape the folder
                if not os.path.realpath(os.path.join(out, m)).startswith(root + os.sep):
                    raise RuntimeError(f"unsafe path in zip: {m}")
            z.extractall(out)
        inner = os.path.join(out, name)
        src = inner if os.path.isdir(inner) else out
        shutil.move(src, target)
    ok = stt_server._model_present(target)
    print(f"  {name}: {'ready' if ok else 'downloaded, but the folder does not look like a Vosk model'}")
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description="Download offline speech-to-text models (Vosk).")
    ap.add_argument("--check", action="store_true", help="only print the status")
    args = ap.parse_args(argv)
    if not args.check:
        print(f"Models folder: {stt_server.MODEL_DIR}")
        for lang, name in stt_server.MODELS.items():
            if not os.path.isabs(stt_server.model_name(lang)):
                try:
                    download(stt_server.model_name(lang), stt_server.MODEL_DIR)
                except Exception as e:
                    print(f"  {name}: FAILED ({e})")
    st = stt_server.status()
    print("vosk installed:", "yes" if st["installed"] else "NO  (run: pip install vosk)")
    for lang, s in st["langs"].items():
        print(f"  {lang}: {s}")
    return 0 if st["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
