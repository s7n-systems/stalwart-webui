#!/usr/bin/env python3
"""Unit tests for verify_archive.apply_layer: layers unpack as the OCI image spec says.

Usage: python3 -I scripts/test_verify_archive.py
"""
import gzip
import io
import os
import sys
import tarfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_archive as v  # noqa: E402

ZIP = "webui/webui.zip"
AGPL = "licenses/AGPL-3.0-only.txt"


def layer(*entries, compress=False):
    """A layer tar from (name, kind, payload) entries: kind file, dir, symlink or hardlink."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, kind, payload in entries:
            info = tarfile.TarInfo(name)
            if kind == "file":
                data = payload or b""
                info.size, info.mode = len(data), 0o444
                tar.addfile(info, io.BytesIO(data))
                continue
            if kind == "dir":
                info.type, info.mode = tarfile.DIRTYPE, payload if payload is not None else 0o755
            elif kind == "symlink":
                info.type, info.linkname = tarfile.SYMTYPE, payload
            elif kind == "hardlink":
                info.type, info.linkname = tarfile.LNKTYPE, payload
            tar.addfile(info)
    data = buf.getvalue()
    return gzip.compress(data) if compress else data


BASE = layer(("webui", "dir", None), (ZIP, "file", b"bundle"), ("licenses", "dir", None), (AGPL, "file", b"agpl"))


def unpack(*layers):
    files, modes = {}, {}
    for data in layers:
        v.apply_layer(data, files, modes)
    return files, modes


class ApplyLayerChecks(unittest.TestCase):
    def test_files_and_modes_of_one_layer(self):
        files, modes = unpack(BASE)
        self.assertEqual(files, {ZIP: b"bundle", AGPL: b"agpl"})
        self.assertEqual((modes["webui"], modes[ZIP]), (0o755, 0o444))

    def test_names_with_a_leading_dot_slash_and_gzip(self):
        files, _ = unpack(layer(("./webui/", "dir", None), ("./" + ZIP, "file", b"x"), compress=True))
        self.assertEqual(files, {ZIP: b"x"})

    def test_later_file_replaces_earlier(self):
        files, _ = unpack(BASE, layer((ZIP, "file", b"other")))
        self.assertEqual(files[ZIP], b"other")

    def test_whiteout_deletes_a_file(self):
        files, modes = unpack(BASE, layer(("webui/.wh.webui.zip", "file", None)))
        self.assertNotIn(ZIP, files)
        self.assertNotIn(ZIP, modes)
        self.assertIn(AGPL, files)

    def test_whiteout_deletes_a_directory_and_its_contents(self):
        files, modes = unpack(BASE, layer((".wh.licenses", "file", None)))
        self.assertEqual(set(files), {ZIP})
        self.assertNotIn("licenses", modes)

    def test_opaque_directory_hides_only_lower_layers(self):
        # The marker may come after the layer's own entries: those stay.
        files, _ = unpack(BASE, layer(("webui", "dir", None), (ZIP, "file", b"new"), ("webui/.wh..wh..opq", "file", None)))
        self.assertEqual(files[ZIP], b"new")
        files, _ = unpack(BASE, layer(("webui", "dir", None), ("webui/.wh..wh..opq", "file", None)))
        self.assertNotIn(ZIP, files)
        self.assertIn(AGPL, files)

    def test_whiteout_then_recreate_in_the_same_layer(self):
        files, _ = unpack(BASE, layer(("webui/.wh.webui.zip", "file", None), (ZIP, "file", b"again")))
        self.assertEqual(files[ZIP], b"again")

    def test_links_replace_a_file(self):
        for kind in ("symlink", "hardlink"):
            files, _ = unpack(BASE, layer((ZIP, kind, "/etc/passwd")))
            self.assertNotIn(ZIP, files, kind)

    def test_non_directory_replaces_a_directory_and_its_contents(self):
        files, modes = unpack(BASE, layer(("licenses", "symlink", "/tmp")))
        self.assertEqual(set(files), {ZIP})
        self.assertNotIn("licenses", modes)

    def test_later_directory_mode_counts(self):
        _, modes = unpack(BASE, layer(("webui", "dir", 0o700)))
        self.assertEqual(modes["webui"], 0o700)
        self.assertIn("webui/ 0o700", v.unreadable(modes))


if __name__ == "__main__":
    unittest.main()
