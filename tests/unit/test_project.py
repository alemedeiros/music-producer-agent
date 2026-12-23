"""Unit tests for .logicx ProjectData chunk walker, bundle cleaner, and template cloner."""

from pathlib import Path
import plistlib
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from logic_pro_agent.project import (
    PROJECT_DATA_MAGIC,
    clean_bundle,
    clone_template,
    inspect_logicx,
    walk_project_data_chunks,
)


def _make_synthetic_project_data(chunks: list[tuple[bytes, int, int, bytes]]) -> bytes:
    body = bytearray()
    for tag, ver, sub, payload in chunks:
        assert len(tag) == 4
        hdr = bytearray(36)
        hdr[0:4] = tag
        struct.pack_into("<HH", hdr, 4, ver, sub)
        struct.pack_into("<I", hdr, 22, 2)
        struct.pack_into("<H", hdr, 26, 2)
        struct.pack_into("<Q", hdr, 28, len(payload))
        body.extend(hdr)
        body.extend(payload)
    root = PROJECT_DATA_MAGIC + struct.pack("<IIIII", 199122, 4, 0x00080001, len(body), 0)
    return root + bytes(body)


def _make_synthetic_logicx(bundle_dir: Path, *, with_transients: bool = False) -> Path:
    (bundle_dir / "Resources").mkdir(parents=True, exist_ok=True)
    alt = bundle_dir / "Alternatives" / "000"
    alt.mkdir(parents=True, exist_ok=True)

    (bundle_dir / "Resources" / "ProjectInformation.plist").write_bytes(
        plistlib.dumps(
            {
                "BundleVersion": 2.0,
                "HasProjectFolder": False,
                "LastSavedFrom": "Logic Pro Creator Studio 13.0 ((null))",
                "VariantNames": {"0": "Template"},
                "VariantNamesV2": {"0": "{PROJECT_NAME}"},
                "WasOnceSavedFromLPX": True,
                "projectAssetFlags": 1,
            },
            fmt=plistlib.FMT_BINARY,
        )
    )
    (alt / "MetaData.plist").write_bytes(
        plistlib.dumps(
            {
                "BeatsPerMinute": 120.0,
                "NumberOfTracks": 2,
                "SampleRate": 48000,
                "SongKey": "C",
                "SongGenderKey": "major",
                "SongSignatureNumerator": 4,
                "SongSignatureDenominator": 4,
                "Version": 4,
            },
            fmt=plistlib.FMT_BINARY,
        )
    )
    (alt / "DisplayState.plist").write_bytes(
        plistlib.dumps(
            {"displayDataVersion": 1, "screensetCurrSlot": 1, "screensetDictArray": [{}]},
            fmt=plistlib.FMT_BINARY,
        )
    )
    pd = _make_synthetic_project_data(
        [
            (b"gnoS", 8, 0xFFFF, b"bplist00" + b"\x00" * 16),
            (b"karT", 6, 23, b"\x00" * 58),
            (b"OCuA", 8, 14, b"GAMETSPP" + b"\x01" * 12),
            (b"ktSU", 2, 0xFFFF, b"\x00" * 8),
        ]
    )
    (alt / "ProjectData").write_bytes(pd)

    if with_transients:
        (alt / "Undo Data.nosync").mkdir()
        (alt / "Undo Data.nosync" / "undo.bin").write_bytes(b"u" * 64)
        (alt / "Project File Backups" / "00").mkdir(parents=True)
        (alt / "Project File Backups" / "00" / "ProjectData").write_bytes(b"b" * 32)
        (alt / "PreviewMovie.mp4").write_bytes(b"m" * 16)
        (alt / "WindowImage.jpg").write_bytes(b"j" * 16)
    return bundle_dir


class TestProject(unittest.TestCase):
    def test_chunk_walker_exact_eof(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pd_path = Path(tmp) / "ProjectData"
            pd_path.write_bytes(
                _make_synthetic_project_data(
                    [
                        (b"gnoS", 8, 0xFFFF, b"bplist001234"),
                        (b"karT", 6, 23, b"x" * 10),
                        (b"OCuA", 8, 14, b"GAMETSPP"),
                    ]
                )
            )
            res = walk_project_data_chunks(pd_path, include_chunks=True)
            self.assertTrue(res["exact_eof"])
            self.assertTrue(res["header_size_matches"])
            self.assertEqual(res["format_version"], 199122)
            self.assertEqual(res["chunk_count"], 3)
            self.assertEqual(res["tag_counts"], {"OCuA": 1, "gnoS": 1, "karT": 1})
            self.assertEqual(res["embedded_bplist00_count"], 1)
            self.assertEqual(res["embedded_gametspp_count"], 1)
            self.assertEqual(res["chunks"][0]["reversed_tag"], "Song")

    def test_chunk_walker_bad_magic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pd_path = Path(tmp) / "ProjectData"
            pd_path.write_bytes(b"BAD!" + b"\x00" * 32)
            with self.assertRaises(ValueError):
                walk_project_data_chunks(pd_path)

    def test_clone_template_cleans_and_preserves_project_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_synthetic_logicx(Path(tmp) / "src.logicx", with_transients=True)
            dst = Path(tmp) / "out.logicx"
            clone_info = clone_template(src, dst, project_name="My Track", clean=True)
            self.assertTrue(clone_info["project_data_unchanged"])
            self.assertTrue(clone_info["updated_project_info"])
            self.assertGreaterEqual(len(clone_info["cleaned_entries"]), 4)

            inspected = inspect_logicx(dst)
            self.assertEqual(inspected["transients_present"], [])
            self.assertEqual(inspected["project_information"]["VariantNames"]["0"], "My Track")
            self.assertEqual(inspected["project_information"]["VariantNamesV2"]["0"], "{PROJECT_NAME}")
            self.assertTrue(inspected["project_data"]["exact_eof"])
            self.assertEqual(inspected["metadata"]["Version"], 4)

    def test_clean_bundle_removes_transients(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_synthetic_logicx(Path(tmp) / "dirty.logicx", with_transients=True)
            removed = clean_bundle(src)
            self.assertIn("Alternatives/000/PreviewMovie.mp4", removed)
            self.assertEqual(inspect_logicx(src)["transients_present"], [])

    def test_clone_template_refuses_overlapping_src_and_dst(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = _make_synthetic_logicx(Path(tmp) / "same.logicx")
            with self.assertRaises(ValueError):
                clone_template(src, src, overwrite=True)
            with self.assertRaises(ValueError):
                clone_template(src, src / "nested.logicx", overwrite=True)
            self.assertTrue((src / "Alternatives" / "000" / "ProjectData").is_file())

    def test_protected_paths_refused_before_mkdir(self) -> None:
        from logic_pro_agent.driver import scaffold_project
        from logic_pro_agent.models import validate_project_plan
        from logic_pro_agent.project import _assert_not_protected_path

        for target in (
            Path.home() / "Music" / "Logic" / "should_not_exist_lpa",
            Path("/Applications/should_not_exist_lpa"),
            Path("/System/should_not_exist_lpa"),
        ):
            with self.assertRaises(PermissionError):
                _assert_not_protected_path(target)

        plan = validate_project_plan({"schema_version": 1, "project_name": "safe-test"})
        protected_out = Path.home() / "Music" / "Logic" / "lpa_should_not_create"
        with self.assertRaises(PermissionError):
            scaffold_project(plan, protected_out, resolve_plugins=False)
        self.assertFalse(protected_out.exists())

    def test_resolve_default_template_and_missing_logic_error(self) -> None:
        from unittest import mock
        from logic_pro_agent.project import LOGIC_QUICKSTART_TEMPLATE, default_repo_root, resolve_template_path

        # No Apple/commercial .logicx binaries should be redistributed inside repo templates/
        repo_templates = default_repo_root() / "templates"
        self.assertEqual(list(repo_templates.glob("*.logicx")), [])

        if LOGIC_QUICKSTART_TEMPLATE.is_dir():
            resolved = resolve_template_path("minimal.logicx", repo_root=default_repo_root())
            self.assertEqual(resolved, LOGIC_QUICKSTART_TEMPLATE)

        # Simulate a host without Logic Pro installed (e.g., CI runner)
        with tempfile.TemporaryDirectory() as tmp:
            fake_missing = Path(tmp) / "MissingQuickstart.logicx"
            with mock.patch("logic_pro_agent.project.LOGIC_QUICKSTART_TEMPLATE", fake_missing):
                with self.assertRaises(FileNotFoundError) as ctx:
                    resolve_template_path("minimal.logicx", repo_root=Path(tmp))
            self.assertIn("--template", str(ctx.exception))
            self.assertIn("Logic Pro", str(ctx.exception))

            # Explicit synthetic bundle path resolves cleanly without Logic Pro
            synth = _make_synthetic_logicx(Path(tmp) / "custom.logicx")
            self.assertEqual(resolve_template_path(synth), synth)


if __name__ == "__main__":
    unittest.main()
