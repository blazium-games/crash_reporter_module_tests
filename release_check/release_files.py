"""The public files of a Blazium release, checked against the checksums of GitHub."""

import hashlib
import io
import json
import os
import pathlib
import urllib.request
import zipfile

REPO = "blazium-games/blazium"
BLOCK = 4 << 20


def _open(url, headers=None):
    request = urllib.request.Request(url, headers={"User-Agent": "blazium-release-check", **(headers or {})})
    return urllib.request.urlopen(request, timeout=120)


def release(tag):
    """The release `tag`, or the newest one when tag is empty."""
    url = f"https://api.github.com/repos/{REPO}/releases/" + (f"tags/{tag}" if tag else "latest")
    token = os.environ.get("GITHUB_TOKEN")
    with _open(url, {"Authorization": f"Bearer {token}"} if token else None) as answer:
        return json.load(answer)


class _Remote(io.RawIOBase):
    """A file on the web that zipfile can read in parts."""

    def __init__(self, url, size):
        self.url, self.size, self.pos, self.block, self.data = url, size, 0, -1, b""

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = offset + (0, self.pos, self.size)[whence]
        return self.pos

    def readinto(self, buffer):
        if self.pos >= self.size:
            return 0
        block = self.pos // BLOCK
        if block != self.block:
            end = min(self.size, (block + 1) * BLOCK) - 1
            with _open(self.url, {"Range": f"bytes={block * BLOCK}-{end}"}) as part:
                if part.status != 206:
                    raise OSError("the server does not send parts of a file")
                self.data, self.block = part.read(), block
        start = self.pos - block * BLOCK
        chunk = self.data[start:start + len(buffer)]
        buffer[:len(chunk)] = chunk
        self.pos += len(chunk)
        return len(chunk)


def open_zip(asset, folder, whole):
    """Opens a zip of the release. `whole` downloads it and compares its checksum.
    Without it only the wanted parts are read, and zip checks each file."""
    if not whole:
        return zipfile.ZipFile(io.BufferedReader(_Remote(asset["browser_download_url"], asset["size"]), BLOCK))
    path = pathlib.Path(folder) / asset["name"]
    digest = hashlib.sha256()
    with _open(asset["browser_download_url"]) as source, open(path, "wb") as target:
        while chunk := source.read(1 << 20):
            digest.update(chunk)
            target.write(chunk)
    expected = asset.get("digest") or ""
    if expected != "sha256:" + digest.hexdigest():
        raise SystemExit(f"{asset['name']}: the checksum is not the one of the release ({expected or 'none given'})")
    print(f"{asset['name']}: checksum is right")
    return zipfile.ZipFile(path)


def asset(info, ending):
    found = [a for a in info["assets"] if a["name"].endswith(ending) and ".mono" not in a["name"] and "_mono_" not in a["name"]]
    if len(found) != 1:
        raise SystemExit(f"release {info['tag_name']} has {len(found)} files that end in {ending}")
    return found[0]
