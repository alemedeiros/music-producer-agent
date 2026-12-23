"""Unit tests for plugins.py (FourCC, auval parsing, VST->AU resolution, .aupreset, .patch/.cst)."""

from pathlib import Path
import plistlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from logic_pro_agent.plugins import (
    _parse_auval_output,
    build_aupreset_plist,
    export_aupreset,
    fourcc_to_int,
    int_to_fourcc,
    resolve_plugin,
    stage_cst_file,
    stage_patch_bundle,
    validate_aupreset,
    write_aupreset,
)


class TestPlugins(unittest.TestCase):
    def test_fourcc_round_trip(self) -> None:
        self.assertEqual(fourcc_to_int("aumu"), 1635085685)
        self.assertEqual(int_to_fourcc(1635085685), "aumu")
        self.assertEqual(fourcc_to_int("Dexd"), 1147500644)
        self.assertEqual(int_to_fourcc(1147500644), "Dexd")
        self.assertEqual(int_to_fourcc(1145525058), "DGSB")
        with self.assertRaises(ValueError):
            fourcc_to_int("abc")

    def test_parse_auval_output(self) -> None:
        sample = (
            "aumu Dexd DGSB  -  Digital Suburban: Dexed\n"
            "aumu SgXT VmbA  -  Surge Synth Team: Surge XT\n"
            "aufx dcmp appl  -  Apple: AUDynamicsProcessor\n"
        )
        all_units = _parse_auval_output(sample)
        self.assertEqual(len(all_units), 3)
        only_fx = _parse_auval_output(sample, type_filter="aufx")
        self.assertEqual(len(only_fx), 1)
        self.assertEqual(only_fx[0]["plugin_name"], "AUDynamicsProcessor")

    def test_resolve_vst_explains_and_maps_to_au(self) -> None:
        catalog = [
            {
                "type": "aumu",
                "subtype": "Dexd",
                "manufacturer": "DGSB",
                "name": "Digital Suburban: Dexed",
                "manufacturer_name": "Digital Suburban",
                "plugin_name": "Dexed",
            }
        ]
        res = resolve_plugin("Dexed.vst3", catalog=catalog)
        self.assertTrue(res["resolved"])
        self.assertTrue(res["vst_detected"])
        self.assertIn("does NOT support VST/VST3", res["explanation"])
        self.assertEqual(res["selected"]["subtype"], "Dexd")

    def test_aupreset_build_and_validate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "Dexed.aupreset"
            n = write_aupreset(
                out,
                type_4cc="aumu",
                subtype_4cc="Dexd",
                manufacturer_4cc="DGSB",
                name="Unit Test Preset",
                data_bytes=b"\x01\x02\x03\x04",
                version=1,
            )
            self.assertGreater(n, 0)
            val = validate_aupreset(out)
            self.assertTrue(val["valid"])
            self.assertEqual(val["fourccs"]["type"], "aumu")
            self.assertEqual(val["fourccs"]["subtype"], "Dexd")
            self.assertEqual(val["data_bytes"], 4)

            # Corrupt binary plist should fail validation
            bad = Path(tmp) / "bad.aupreset"
            bad.write_bytes(plistlib.dumps({"name": "missing keys"}, fmt=plistlib.FMT_BINARY))
            bad_val = validate_aupreset(bad)
            self.assertFalse(bad_val["valid"])
            self.assertGreaterEqual(len(bad_val["errors"]), 5)

        raw_xml = build_aupreset_plist(
            type_4cc="aufx",
            subtype_4cc="dcmp",
            manufacturer_4cc="appl",
            name="Comp",
            data_bytes=b"abc",
        )
        self.assertTrue(raw_xml.startswith(b"<?xml"))

    def test_stage_patch_and_cst(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_patch = Path(tmp) / "Origin.patch"
            src_patch.mkdir()
            (src_patch / "#Root.cst").write_bytes(b"OCuA" + b"\x00" * 32)
            (src_patch / "data.plist").write_bytes(
                plistlib.dumps(
                    {
                        "VersionPatches": 40014,
                        "channels": [
                            {
                                "Filename": "#Root.cst",
                                "Root": True,
                                "Channel_name": "Old Name",
                                "Channel_seqColorIndex": 0,
                                "Track_icon": 100,
                            }
                        ],
                    },
                    fmt=plistlib.FMT_BINARY,
                )
            )
            dst_dir = Path(tmp) / "staged"
            info = stage_patch_bundle(
                src_patch,
                dst_dir,
                new_name="Renamed",
                channel_name="New Lead",
                color_index=28,
                icon_id=191,
            )
            self.assertTrue(info["updated_metadata"])
            self.assertTrue(info["has_root_cst"])
            dp = plistlib.loads((Path(info["staged_path"]) / "data.plist").read_bytes())
            self.assertEqual(dp["channels"][0]["Channel_name"], "New Lead")
            self.assertEqual(dp["channels"][0]["Channel_seqColorIndex"], 28)
            self.assertEqual(dp["channels"][0]["Track_icon"], 191)
            # #Root.cst bytes preserved unchanged
            self.assertEqual(
                (Path(info["staged_path"]) / "#Root.cst").read_bytes(),
                (src_patch / "#Root.cst").read_bytes(),
            )

            src_cst = Path(tmp) / "Strip.cst"
            src_cst.write_bytes(b"CST_DATA")
            cst_info = stage_cst_file(src_cst, dst_dir, new_name="MyStrip")
            self.assertEqual(Path(cst_info["staged_path"]).read_bytes(), b"CST_DATA")

    def test_export_aupreset_forwards_inspector_bin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mock_bin = Path(tmp) / "mock-au-inspector"
            mock_bin.write_text(
                "#!/bin/sh\n"
                "if [ \"$1\" = \"list\" ]; then\n"
                "  echo '{\"count\":1,\"units\":[{\"type\":\"aumu\",\"subtype\":\"Mock\",\"manufacturer\":\"Test\",\"name\":\"Test: MockSynth\",\"manufacturer_name\":\"Test\",\"plugin_name\":\"MockSynth\"}]}'\n"
                "  exit 0\n"
                "fi\n"
                "if [ \"$1\" = \"export-preset\" ]; then\n"
                "  echo '{\"ok\":true,\"out\":\"mock.aupreset\",\"bytes\":10}'\n"
                "  exit 0\n"
                "fi\n"
                "exit 1\n",
                encoding="utf-8",
            )
            mock_bin.chmod(0o755)
            res = export_aupreset(
                query="MockSynth",
                out_path=Path(tmp) / "mock.aupreset",
                inspector_bin=mock_bin,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["unit"]["subtype"], "Mock")

    def test_stage_rejects_path_traversal_and_protected_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_patch = Path(tmp) / "Origin.patch"
            src_patch.mkdir()
            src_cst = Path(tmp) / "Strip.cst"
            src_cst.write_bytes(b"CST_DATA")
            dst_dir = Path(tmp) / "staged"
            for bad_name in ("../escape", "sub/name", "a\\b", ".", "bad\x00n"):
                with self.assertRaises(ValueError):
                    stage_patch_bundle(src_patch, dst_dir, new_name=bad_name)
                with self.assertRaises(ValueError):
                    stage_cst_file(src_cst, dst_dir, new_name=bad_name)
            for protected_dir in (Path.home() / "Music" / "Logic", Path("/Applications"), Path("/System")):
                with self.assertRaises(PermissionError):
                    stage_patch_bundle(src_patch, protected_dir / "x")
                with self.assertRaises(PermissionError):
                    stage_cst_file(src_cst, protected_dir / "x")
                with self.assertRaises(PermissionError):
                    write_aupreset(
                        protected_dir / "x.aupreset",
                        type_4cc="aumu",
                        subtype_4cc="Dexd",
                        manufacturer_4cc="DGSB",
                        name="No",
                        data_bytes=b"x",
                    )


if __name__ == "__main__":
    unittest.main()
