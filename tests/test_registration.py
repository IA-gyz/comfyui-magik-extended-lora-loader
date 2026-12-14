import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bootstrap import REPO_ROOT, ROUTES, EnvMixin, folder_paths, impl, pack


class RegistrationTests(EnvMixin, unittest.TestCase):
    def test_node_class_mapping(self):
        self.assertEqual(
            pack.NODE_CLASS_MAPPINGS,
            {"MagikExtendedLoraLoader": impl.MagikExtendedLoraLoader},
        )

    def test_display_name_mapping(self):
        self.assertEqual(
            pack.NODE_DISPLAY_NAME_MAPPINGS,
            {"MagikExtendedLoraLoader": "Magik Extended Lora Loader"},
        )

    def test_web_directory_points_at_js(self):
        self.assertEqual(pack.WEB_DIRECTORY, "./js")
        js_dir = REPO_ROOT / "js"
        self.assertTrue(js_dir.is_dir())
        self.assertTrue(list(js_dir.glob("*.js")))

    def test_node_metadata(self):
        cls = impl.MagikExtendedLoraLoader
        self.assertEqual(cls.CATEGORY, "Magik/Loaders")
        self.assertEqual(cls.RETURN_TYPES, ("MODEL", "STRING", "STRING"))
        self.assertEqual(cls.RETURN_NAMES, ("MODEL", "text_prompt", "export"))
        self.assertEqual(cls.FUNCTION, "load_lora_multi_extended")

    def test_input_types_structure(self):
        self.add_lora("demo.safetensors")
        inputs = impl.MagikExtendedLoraLoader.INPUT_TYPES()

        self.assertEqual(
            set(inputs["required"]), {"model", "lora_template", "lora_list"}
        )
        # model is passed through unchanged from the parent node
        self.assertEqual(inputs["required"]["model"], ("MODEL",))

        template_options, template_default = inputs["required"]["lora_template"]
        self.assertEqual(template_default, {"default": ""})
        self.assertEqual(template_options[0], "")
        self.assertIn("demo.safetensors", template_options)

        self.assertEqual(
            inputs["required"]["lora_list"],
            ("STRING", {"default": "[]", "multiline": True}),
        )

        self.assertEqual(set(inputs.get("optional", {})), {"text_prompt"})
        self.assertEqual(
            inputs["optional"]["text_prompt"],
            ("STRING", {"forceInput": True, "default": ""}),
        )

    def test_input_types_survives_folder_scan_failure(self):
        # Call #1 (parent stub INPUT_TYPES) succeeds; the pack's own scan
        # (call #2) fails, exercising its defensive fallback.
        folder_paths.fail_after_calls = 1
        inputs = impl.MagikExtendedLoraLoader.INPUT_TYPES()
        template_options = inputs["required"]["lora_template"][0]
        self.assertEqual(template_options, [""])

    def test_endpoints_registered(self):
        expected = {
            "/magik_extended_lora_loader/get_lora_cover": impl.GetLoraCoverEndpoint,
            "/magik_extended_lora_loader/get_lora_link": impl.GetLoraLinkEndpoint,
            "/magik_extended_lora_loader/get_lora_preview": impl.GetLoraPreviewEndpoint,
            "/magik_extended_lora_loader/set_lora_preview": impl.SetLoraPreviewEndpoint,
            "/magik_extended_lora_loader/reorder_lora_preview": impl.ReorderLoraPreviewEndpoint,
            "/magik_extended_lora_loader/stack_presets": impl.StackPresetsEndpoint,
        }
        self.assertEqual(ROUTES, expected)


if __name__ == "__main__":
    unittest.main()