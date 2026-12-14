import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bootstrap import EnvMixin, impl


class WithinDirectoryTests(EnvMixin, unittest.TestCase):
    def test_path_inside_base(self):
        base = self.root / "loras"
        base.mkdir()
        self.assertTrue(impl._is_within_directory(str(base), str(base / "a.safetensors")))
        self.assertTrue(impl._is_within_directory(str(base), str(base / "sub" / "a.safetensors")))

    def test_path_outside_base(self):
        base = self.root / "loras"
        base.mkdir()
        outside = self.root / "other" / "a.safetensors"
        outside.parent.mkdir()
        self.assertFalse(impl._is_within_directory(str(base), str(outside)))

    def test_traversal_escaped_path(self):
        base = self.root / "loras"
        base.mkdir()
        self.assertFalse(impl._is_within_directory(str(base), str(base / ".." / "secrets.txt")))

    def test_empty_inputs(self):
        self.assertFalse(impl._is_within_directory("", "/tmp"))
        self.assertFalse(impl._is_within_directory(str(self.root), ""))
        self.assertFalse(impl._is_within_directory(None, None))


class WithinLorasFolderTests(EnvMixin, unittest.TestCase):
    def test_registered_folder(self):
        lora = self.add_lora("demo.safetensors")
        self.assertTrue(impl._is_within_loras_folder(str(lora)))

    def test_unregistered_path(self):
        outside = self.root / "elsewhere" / "x.safetensors"
        outside.parent.mkdir(parents=True)
        self.assertFalse(impl._is_within_loras_folder(str(outside)))

    def test_no_registered_folders(self):
        self.assertFalse(impl._is_within_loras_folder(str(self.root / "x.safetensors")))


class StackPresetsTests(EnvMixin, unittest.TestCase):
    def test_missing_file_returns_empty(self):
        self.assertEqual(impl.load_stack_presets(), {})

    def test_save_load_roundtrip(self):
        presets = {
            "stack A": {"description": "d", "loras": [{"lora_name": "a.safetensors"}]},
            "stack B": {"description": "", "loras": []},
        }
        impl.save_stack_presets(presets)
        self.assertTrue(self.preset_file().is_file())
        self.assertEqual(impl.load_stack_presets(), presets)

    def test_unicode_preserved(self):
        impl.save_stack_presets({"étoile": {"description": "café", "loras": []}})
        self.assertEqual(impl.load_stack_presets(), {"étoile": {"description": "café", "loras": []}})

    def test_non_dict_json_raises(self):
        self.write_json_store("stack_presets.json", [1, 2, 3])
        with self.assertRaises(ValueError):
            impl.load_stack_presets()

    def test_non_dict_values_filtered(self):
        self.write_json_store("stack_presets.json", {"good": {"loras": []}, "bad": 42})
        self.assertEqual(impl.load_stack_presets(), {"good": {"loras": []}})

    def test_save_leaves_no_temp_files(self):
        impl.save_stack_presets({"a": {"loras": []}})
        entries = list(self.preset_file().parent.iterdir())
        self.assertEqual(entries, [self.preset_file()])


class CleanPresetNameTests(EnvMixin, unittest.TestCase):
    def test_variants(self):
        self.assertEqual(impl._clean_preset_name(None), "")
        self.assertEqual(impl._clean_preset_name(""), "")
        self.assertEqual(impl._clean_preset_name("   "), "")
        self.assertEqual(impl._clean_preset_name("  my stack  "), "my stack")
        self.assertEqual(impl._clean_preset_name("x" * 100), "x" * 100)
        self.assertEqual(impl._clean_preset_name("x" * 101), "")


class SanitizeStackPresetTests(EnvMixin, unittest.TestCase):
    def test_non_dict_raises(self):
        with self.assertRaises(ValueError):
            impl._sanitize_stack_preset([])

    def test_missing_loras_raises(self):
        with self.assertRaises(ValueError):
            impl._sanitize_stack_preset({"description": "x"})

    def test_loras_not_list_raises(self):
        with self.assertRaises(ValueError):
            impl._sanitize_stack_preset({"loras": "nope"})

    def test_entry_defaults(self):
        result = impl._sanitize_stack_preset({"loras": [{"lora_name": "a.safetensors"}]})
        self.assertEqual(result["description"], "")
        self.assertEqual(result["loras"], [{
            "enabled": True,
            "export": True,
            "lora_name": "a.safetensors",
            "strength_model": 1.0,
            "description": "",
            "triggers": "",
        }])

    def test_entry_normalization(self):
        result = impl._sanitize_stack_preset({"description": "top", "loras": [{
            "enabled": False,
            "export": False,
            "lora_name": 42,
            "strength_model": "0.8",
            "description": None,
            "triggers": 7,
        }]})
        self.assertEqual(result["description"], "top")
        self.assertEqual(result["loras"], [{
            "enabled": False,
            "export": False,
            "lora_name": "",
            "strength_model": 0.8,
            "description": "",
            "triggers": "",
        }])

    def test_invalid_strength_falls_back(self):
        result = impl._sanitize_stack_preset({"loras": [{"strength_model": "abc"}]})
        self.assertEqual(result["loras"][0]["strength_model"], 1.0)

    def test_none_strength_falls_back(self):
        result = impl._sanitize_stack_preset({"loras": [{"strength_model": None}]})
        self.assertEqual(result["loras"][0]["strength_model"], 1.0)

    def test_non_finite_strength_falls_back(self):
        result = impl._sanitize_stack_preset(
            {"loras": [{"strength_model": float("nan")}]}
        )
        self.assertEqual(result["loras"][0]["strength_model"], 1.0)

    def test_strength_clamped_to_widget_range(self):
        result = impl._sanitize_stack_preset({"loras": [
            {"strength_model": 500}, {"strength_model": -500},
        ]})
        self.assertEqual(result["loras"][0]["strength_model"], 100.0)
        self.assertEqual(result["loras"][1]["strength_model"], -100.0)

    def test_flag_string_forms_match_runtime(self):
        result = impl._sanitize_stack_preset({"loras": [{
            "enabled": "false",
            "export": "OFF",
        }, {
            "enabled": "true",
            "export": "1",
        }, {
            "enabled": None,
            "export": 0,
        }]})
        self.assertFalse(result["loras"][0]["enabled"])
        self.assertFalse(result["loras"][0]["export"])
        self.assertTrue(result["loras"][1]["enabled"])
        self.assertTrue(result["loras"][1]["export"])
        # explicit null/0 are falsy at runtime, so they sanitize to disabled
        self.assertFalse(result["loras"][2]["enabled"])
        self.assertFalse(result["loras"][2]["export"])

    def test_height_keys_kept_only_when_positive_numbers(self):
        result = impl._sanitize_stack_preset({"loras": [{
            "desc_height": 120,
            "trig_height": 2.5,
        }]})
        entry = result["loras"][0]
        self.assertEqual(entry["desc_height"], 120)
        self.assertEqual(entry["trig_height"], 2.5)

    def test_height_keys_dropped_when_invalid(self):
        result = impl._sanitize_stack_preset({"loras": [{
            "desc_height": 0,
            "trig_height": -5,
        }]})
        entry = result["loras"][0]
        self.assertNotIn("desc_height", entry)
        self.assertNotIn("trig_height", entry)

    def test_height_keys_dropped_for_bool_and_str(self):
        result = impl._sanitize_stack_preset({"loras": [{
            "desc_height": True,
            "trig_height": "100",
        }]})
        entry = result["loras"][0]
        self.assertNotIn("desc_height", entry)
        self.assertNotIn("trig_height", entry)

    def test_non_dict_entries_skipped(self):
        result = impl._sanitize_stack_preset({"loras": ["x", 5, {"lora_name": "a"}]})
        self.assertEqual(len(result["loras"]), 1)


class SidecarTests(EnvMixin, unittest.TestCase):
    def test_no_sidecar(self):
        lora = self.add_lora("demo.safetensors")
        self.assertEqual(impl._sidecar_cover_paths(str(lora)), [])
        self.assertIsNone(impl._sidecar_cover_path(str(lora)))

    def test_sidecar_discovery_lowercase_and_uppercase(self):
        lora = self.add_lora("demo.safetensors")
        png = self.write_sidecar(lora, ".png")
        upper = self.write_sidecar(lora, ".PNG", data=b"alt")
        paths = impl._sidecar_cover_paths(str(lora))
        # extension list order: lowercase extensions come first
        self.assertEqual(paths, [str(png), str(upper)])
        self.assertEqual(impl._sidecar_cover_path(str(lora)), str(png))

    def test_all_supported_extensions_found(self):
        lora = self.add_lora("demo.safetensors")
        created = []
        for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            created.append(self.write_sidecar(lora, ext))
        paths = impl._sidecar_cover_paths(str(lora))
        self.assertEqual(sorted(paths), sorted(str(p) for p in created))

    def test_sidecar_deduped_by_realpath(self):
        lora = self.add_lora("demo.safetensors")
        png = self.write_sidecar(lora, ".png")
        # On case-insensitive filesystems .PNG resolves to the same file;
        # a symlink reproduces that so realpath dedup can be tested on Linux.
        upper = Path(str(lora).rsplit(".", 1)[0] + ".PNG")
        upper.symlink_to(png)
        self.assertEqual(impl._sidecar_cover_paths(str(lora)), [str(png)])


class LinkedPreviewFilesTests(EnvMixin, unittest.TestCase):
    def test_modern_files_list(self):
        link = {"files": [
            {"file": "a.png", "kind": "video"},
            {"file": "b.jpg"},
        ]}
        self.assertEqual(
            impl._linked_preview_files(link),
            [("a.png", "video"), ("b.jpg", "image")],
        )

    def test_legacy_single_file(self):
        link = {"file": "c.png", "kind": "video"}
        self.assertEqual(impl._linked_preview_files(link), [("c.png", "video")])

    def test_legacy_without_file(self):
        self.assertEqual(impl._linked_preview_files({"kind": "image"}), [])

    def test_files_not_a_list_falls_back_to_legacy(self):
        link = {"files": "broken", "file": "d.png", "kind": "image"}
        self.assertEqual(impl._linked_preview_files(link), [("d.png", "image")])

    def test_invalid_entries_skipped_and_names_cleaned(self):
        link = {"files": [
            "not-a-dict",
            {"file": ""},
            {"file": "/tmp/sneaky/../e.png", "kind": "audio"},
        ]}
        self.assertEqual(impl._linked_preview_files(link), [("e.png", "image")])

    def test_non_dict_link(self):
        self.assertEqual(impl._linked_preview_files(None), [])


class ResolvePreviewsTests(EnvMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.lora = self.add_lora("demo.safetensors")
        self.previews_dir.mkdir(parents=True, exist_ok=True)

    def _link(self, files):
        self.write_json_store("preview_links.json", {"demo.safetensors": {"files": files}})

    def test_no_links_returns_sidecars(self):
        sidecar = self.write_sidecar(self.lora, ".png")
        self.assertEqual(
            impl._resolve_previews("demo.safetensors", str(self.lora)),
            [(str(sidecar), "image", False)],
        )

    def test_custom_preview_first(self):
        custom = self.previews_dir / "custom.png"
        custom.write_bytes(b"custom")
        sidecar = self.write_sidecar(self.lora, ".jpg")
        self._link([{"file": "custom.png", "kind": "image"}])
        self.assertEqual(
            impl._resolve_previews("demo.safetensors", str(self.lora)),
            [(str(custom), "image", True), (str(sidecar), "image", False)],
        )

    def test_missing_custom_file_excluded(self):
        sidecar = self.write_sidecar(self.lora, ".png")
        self._link([{"file": "gone.png", "kind": "image"}])
        self.assertEqual(
            impl._resolve_previews("demo.safetensors", str(self.lora)),
            [(str(sidecar), "image", False)],
        )

    def test_nothing_available(self):
        self.assertEqual(
            impl._resolve_previews("demo.safetensors", str(self.lora)),
            [],
        )

    def test_corrupt_links_file_raises(self):
        path = self.write_json_store("preview_links.json", {"demo.safetensors": 42})
        path.write_text("[1,2,3]", encoding="utf-8")
        with self.assertRaises(ValueError):
            impl._resolve_previews("demo.safetensors", str(self.lora))


class PreviewTokenTests(EnvMixin, unittest.TestCase):
    def test_stable_for_unchanged_file(self):
        path = self.root / "f.png"
        path.write_bytes(b"abc")
        self.assertEqual(impl._preview_token(str(path)), impl._preview_token(str(path)))

    def test_changes_when_file_changes(self):
        path = self.root / "f.png"
        path.write_bytes(b"abc")
        before = impl._preview_token(str(path))
        path.write_bytes(b"abcdef")
        self.assertNotEqual(before, impl._preview_token(str(path)))

    def test_missing_file_returns_zero(self):
        self.assertEqual(impl._preview_token(str(self.root / "nope.png")), "0")


class PreviewsDirTests(EnvMixin, unittest.TestCase):
    def test_default_is_under_user_directory(self):
        os.environ.pop(impl.PREVIEWS_DIR_ENV_VAR, None)
        expected = os.path.join(
            str(self.root), "magik_extended_lora_loader", "previews"
        )
        self.assertEqual(impl._previews_dir(), expected)

    def test_env_override_wins(self):
        os.environ[impl.PREVIEWS_DIR_ENV_VAR] = str(self.root / "custom-previews")
        self.assertEqual(
            impl._previews_dir(), str(self.root / "custom-previews")
        )


if __name__ == "__main__":
    unittest.main()