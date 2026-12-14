import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bootstrap import EnvMixin, LOAD_CALLS, LoraLoaderModelOnly, folder_paths, impl


class CleanTextTests(EnvMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.node = impl.MagikExtendedLoraLoader()

    def test_clean_text_variants(self):
        cases = [
            (None, ""),
            ("  x  ", "x"),
            ("[object Object]", ""),
            ("undefined", ""),
            ("null", ""),
            ("", ""),
            (42, "42"),
        ]
        for value, expected in cases:
            self.assertEqual(self.node._clean_text(value), expected)


class ParseLoraListTests(EnvMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.node = impl.MagikExtendedLoraLoader()

    def test_empty_and_invalid_inputs_return_empty_list(self):
        self.assertEqual(self.node._parse_lora_list(""), [])
        self.assertEqual(self.node._parse_lora_list(None), [])
        self.assertEqual(self.node._parse_lora_list("not json"), [])
        self.assertEqual(self.node._parse_lora_list("5"), [])
        self.assertEqual(self.node._parse_lora_list('"str"'), [])

    def test_dict_input_returns_empty_list(self):
        self.assertEqual(self.node._parse_lora_list({"a": 1}), [])

    def test_json_string_list_is_parsed(self):
        parsed = self.node._parse_lora_list('[{"lora_name": "x.safetensors"}]')
        self.assertEqual(parsed, [{"lora_name": "x.safetensors"}])

    def test_list_input_passes_through(self):
        entries = [{"lora_name": "a.safetensors"}, {"lora_name": "b.safetensors"}]
        self.assertEqual(self.node._parse_lora_list(entries), entries)


class LoadLoraMultiExtendedTests(EnvMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.node = impl.MagikExtendedLoraLoader()

    @staticmethod
    def entry(name, **kwargs):
        return {"lora_name": name, **kwargs}

    def run_node(self, model="M0", lora_list="[]", text_prompt=""):
        return self.node.load_lora_multi_extended(
            model=model,
            lora_template="",
            lora_list=lora_list,
            text_prompt=text_prompt,
        )

    def test_defaults_pass_model_through(self):
        self.assertEqual(self.run_node(), ("M0", "", ""))
        self.assertEqual(LOAD_CALLS, [])

    def test_valid_lora_applied_with_triggers_and_export(self):
        self.add_lora("demo.safetensors")
        model, prompt, export = self.run_node(
            lora_list=json.dumps([
                self.entry("demo.safetensors", strength_model=0.8, triggers="dh_style"),
            ]),
        )
        self.assertEqual(model, "M0")
        self.assertEqual(prompt, "dh_style")
        self.assertEqual(export, "demo.safetensors-0.8")

        self.assertEqual(len(LOAD_CALLS), 1)
        call = LOAD_CALLS[0]
        self.assertEqual(call["lora_name"], "demo.safetensors")
        self.assertEqual(call["strength_model"], 0.8)
        self.assertIsNone(call["clip"])
        self.assertEqual(call["strength_clip"], 0.0)

    def test_model_threading_and_order_across_loras(self):
        LoraLoaderModelOnly.patch_tag = True
        self.add_lora("a.safetensors")
        self.add_lora("b.safetensors")
        result = self.run_node(lora_list=json.dumps([
            self.entry("a.safetensors"),
            self.entry("b.safetensors"),
        ]))
        self.assertEqual(result[0], "M0+a.safetensors+b.safetensors")
        self.assertEqual(LOAD_CALLS[0]["model"], "M0")
        self.assertEqual(LOAD_CALLS[1]["model"], "M0+a.safetensors")

    def test_prompt_prepend_and_multiple_triggers(self):
        self.add_lora("a.safetensors")
        self.add_lora("b.safetensors")
        result = self.run_node(
            lora_list=json.dumps([
                self.entry("a.safetensors", triggers="trigA"),
                self.entry("b.safetensors", triggers="trigB"),
            ]),
            text_prompt="base prompt",
        )
        self.assertEqual(result[1], "base prompt\ntrigA\ntrigB")
        self.assertEqual(result[2], "a.safetensors-1.0_b.safetensors-1.0")

    def test_text_prompt_sentinel_values_dropped(self):
        self.add_lora("a.safetensors")
        for sentinel in ("[object Object]", "undefined", "null", "   "):
            result = self.run_node(
                lora_list=json.dumps([self.entry("a.safetensors")]),
                text_prompt=sentinel,
            )
            self.assertEqual(result[1], "", f"sentinel {sentinel!r} should be dropped")

    def test_trigger_sentinel_dropped(self):
        self.add_lora("a.safetensors")
        result = self.run_node(lora_list=json.dumps([
            self.entry("a.safetensors", triggers="[object Object]"),
        ]))
        self.assertEqual(result[1], "")

    def test_disabled_entries_skipped(self):
        self.add_lora("a.safetensors")
        for flag in (False, "false", "FALSE", "0", "no", "off"):
            with self.subTest(enabled=flag):
                LOAD_CALLS.clear()
                result = self.run_node(lora_list=json.dumps([
                    self.entry("a.safetensors", enabled=flag, triggers="x"),
                ]))
                self.assertEqual(LOAD_CALLS, [])
                self.assertEqual(result, ("M0", "", ""))

    def test_enabled_string_variants_apply(self):
        self.add_lora("a.safetensors")
        for flag in (True, "true", "1", "yes"):
            with self.subTest(enabled=flag):
                LOAD_CALLS.clear()
                self.run_node(lora_list=json.dumps([
                    self.entry("a.safetensors", enabled=flag),
                ]))
                self.assertEqual(len(LOAD_CALLS), 1)

    def test_missing_lora_skipped(self):
        result = self.run_node(lora_list=json.dumps([
            self.entry("ghost.safetensors"),
        ]))
        self.assertEqual(result, ("M0", "", ""))
        self.assertEqual(LOAD_CALLS, [])

    def test_lora_outside_loras_folder_skipped(self):
        path = self.root / "elsewhere" / "evil.safetensors"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"0" * 16)
        # registered in lora_files but its directory is NOT in lora_dirs
        folder_paths.lora_files["evil.safetensors"] = str(path)
        result = self.run_node(lora_list=json.dumps([
            self.entry("evil.safetensors"),
        ]))
        self.assertEqual(result, ("M0", "", ""))
        self.assertEqual(LOAD_CALLS, [])

    def test_deleted_file_skipped(self):
        lora = self.add_lora("gone.safetensors")
        lora.unlink()  # still registered, but missing on disk
        result = self.run_node(lora_list=json.dumps([
            self.entry("gone.safetensors"),
        ]))
        self.assertEqual(result, ("M0", "", ""))
        self.assertEqual(LOAD_CALLS, [])

    def test_invalid_strength_falls_back_to_one(self):
        self.add_lora("a.safetensors")
        result = self.run_node(lora_list=json.dumps([
            self.entry("a.safetensors", strength_model="abc"),
        ]))
        self.assertEqual(LOAD_CALLS[0]["strength_model"], 1.0)
        self.assertEqual(result[2], "a.safetensors-1.0")

    def test_none_strength_falls_back_to_one(self):
        self.add_lora("a.safetensors")
        result = self.run_node(lora_list=json.dumps([
            self.entry("a.safetensors", strength_model=None),
        ]))
        self.assertEqual(LOAD_CALLS[0]["strength_model"], 1.0)
        self.assertEqual(result[2], "a.safetensors-1.0")

    def test_non_finite_strength_falls_back_to_one(self):
        self.add_lora("a.safetensors")
        for raw in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(raw=raw):
                LOAD_CALLS.clear()
                result = self.run_node(lora_list=json.dumps([
                    self.entry("a.safetensors", strength_model=float(raw)),
                ]))
                self.assertEqual(LOAD_CALLS[0]["strength_model"], 1.0)
                self.assertEqual(result[2], "a.safetensors-1.0")

    def test_strength_clamped_to_widget_range(self):
        self.add_lora("a.safetensors")
        self.run_node(lora_list=json.dumps([
            self.entry("a.safetensors", strength_model=500),
        ]))
        self.assertEqual(LOAD_CALLS[0]["strength_model"], 100.0)
        self.run_node(lora_list=json.dumps([
            self.entry("a.safetensors", strength_model=-500),
        ]))
        self.assertEqual(LOAD_CALLS[-1]["strength_model"], -100.0)

    def test_string_strength_converted(self):
        self.add_lora("a.safetensors")
        result = self.run_node(lora_list=json.dumps([
            self.entry("a.safetensors", strength_model="0.5"),
        ]))
        self.assertEqual(LOAD_CALLS[0]["strength_model"], 0.5)
        self.assertEqual(result[2], "a.safetensors-0.5")

    def test_export_disabled_still_loads_and_adds_triggers(self):
        self.add_lora("a.safetensors")
        result = self.run_node(lora_list=json.dumps([
            self.entry("a.safetensors", export=False, triggers="trig"),
        ]))
        self.assertEqual(len(LOAD_CALLS), 1)
        self.assertEqual(result[1], "trig")
        self.assertEqual(result[2], "")

    def test_non_dict_entries_skipped(self):
        self.add_lora("a.safetensors")
        result = self.run_node(lora_list=json.dumps([
            "nope", 42, None, self.entry("a.safetensors"),
        ]))
        self.assertEqual(len(LOAD_CALLS), 1)
        self.assertEqual(result[2], "a.safetensors-1.0")

    def test_empty_lora_name_skipped(self):
        self.add_lora("a.safetensors")
        result = self.run_node(lora_list=json.dumps([self.entry("")]))
        self.assertEqual(LOAD_CALLS, [])
        self.assertEqual(result[2], "")


if __name__ == "__main__":
    unittest.main()