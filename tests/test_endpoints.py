import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from aiohttp import web

from bootstrap import (
    EnvMixin,
    FakePostData,
    FakeRequest,
    FakeUpload,
    file_response_path,
    folder_paths,
    impl,
    response_body,
    response_json,
)


class GetLoraCoverTests(EnvMixin, unittest.IsolatedAsyncioTestCase):
    async def test_missing_name_is_400(self):
        resp = await impl.GetLoraCoverEndpoint(FakeRequest()).get()
        self.assertEqual(resp.status, 400)

    async def test_unknown_lora_is_404(self):
        resp = await impl.GetLoraCoverEndpoint(
            FakeRequest(query={"name": "ghost.safetensors"})
        ).get()
        self.assertEqual(resp.status, 404)

    async def test_sidecar_is_served(self):
        lora = self.add_lora("demo.safetensors")
        sidecar = self.write_sidecar(lora, ".png")
        resp = await impl.GetLoraCoverEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).get()
        self.assertEqual(resp.status, 200)
        self.assertIsInstance(resp, web.FileResponse)
        self.assertEqual(file_response_path(resp), str(sidecar))
        self.assertEqual(resp.headers.get("Cache-Control"), "public, max-age=86400")

    async def test_no_sidecar_is_404(self):
        self.add_lora("demo.safetensors")
        resp = await impl.GetLoraCoverEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).get()
        self.assertEqual(resp.status, 404)

    async def test_backslash_name_is_normalized(self):
        lora = self.add_lora("sub/demo.safetensors")
        self.write_sidecar(lora, ".png")
        resp = await impl.GetLoraCoverEndpoint(
            FakeRequest(query={"name": "sub\\demo.safetensors"})
        ).get()
        self.assertEqual(resp.status, 200)
        self.assertIn(("loras", "sub/demo.safetensors"), folder_paths.full_path_calls)


class GetLoraLinkTests(EnvMixin, unittest.IsolatedAsyncioTestCase):
    async def test_missing_name_is_400(self):
        resp = await impl.GetLoraLinkEndpoint(FakeRequest()).get()
        self.assertEqual(resp.status, 400)

    async def test_unknown_lora_is_404(self):
        resp = await impl.GetLoraLinkEndpoint(
            FakeRequest(query={"name": "ghost.safetensors"})
        ).get()
        self.assertEqual(resp.status, 404)

    async def test_url_sidecar_is_returned(self):
        lora = self.add_lora("demo.safetensors")
        sidecar = Path(str(lora).rsplit(".", 1)[0] + ".url")
        sidecar.write_text(
            "[InternetShortcut]\nURL=https://civitai.com/models/123\n",
            encoding="utf-8",
        )
        resp = await impl.GetLoraLinkEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).get()
        self.assertEqual(resp.status, 200)
        self.assertEqual(await response_json(resp), {"url": "https://civitai.com/models/123"})

    async def test_uppercase_url_extension(self):
        lora = self.add_lora("demo.safetensors")
        sidecar = Path(str(lora).rsplit(".", 1)[0] + ".URL")
        sidecar.write_text("URL=https://example.com/x\n", encoding="utf-8")
        resp = await impl.GetLoraLinkEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).get()
        self.assertEqual(await response_json(resp), {"url": "https://example.com/x"})

    async def test_shortcut_without_url_line_is_404(self):
        lora = self.add_lora("demo.safetensors")
        sidecar = Path(str(lora).rsplit(".", 1)[0] + ".url")
        sidecar.write_text("[InternetShortcut]\n", encoding="utf-8")
        resp = await impl.GetLoraLinkEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).get()
        self.assertEqual(resp.status, 404)

    async def test_no_shortcut_is_404(self):
        self.add_lora("demo.safetensors")
        resp = await impl.GetLoraLinkEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).get()
        self.assertEqual(resp.status, 404)


class GetLoraPreviewTests(EnvMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.lora = self.add_lora("demo.safetensors")
        self.previews_dir.mkdir(parents=True, exist_ok=True)

    def _link(self, files):
        self.write_json_store(
            "preview_links.json", {"demo.safetensors": {"files": files}}
        )

    async def test_missing_name_is_400(self):
        resp = await impl.GetLoraPreviewEndpoint(FakeRequest()).get()
        self.assertEqual(resp.status, 400)

    async def test_unknown_lora_is_404(self):
        resp = await impl.GetLoraPreviewEndpoint(
            FakeRequest(query={"name": "ghost.safetensors"})
        ).get()
        self.assertEqual(resp.status, 404)

    async def test_no_previews_is_404(self):
        resp = await impl.GetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).get()
        self.assertEqual(resp.status, 404)

    async def test_sidecar_served_with_cache_control(self):
        sidecar = self.write_sidecar(self.lora, ".png")
        resp = await impl.GetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).get()
        self.assertEqual(resp.status, 200)
        self.assertEqual(file_response_path(resp), str(sidecar))
        self.assertEqual(resp.headers["Cache-Control"], "public, max-age=86400")

    async def test_custom_preview_preferred_over_sidecar(self):
        custom = self.previews_dir / "custom.png"
        custom.write_bytes(b"custom")
        self.write_sidecar(self.lora, ".jpg")
        self._link([{"file": "custom.png", "kind": "image"}])
        resp = await impl.GetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).get()
        self.assertEqual(file_response_path(resp), str(custom))

    async def test_index_selection(self):
        custom = self.previews_dir / "custom.png"
        custom.write_bytes(b"custom")
        sidecar = self.write_sidecar(self.lora, ".jpg")
        self._link([{"file": "custom.png", "kind": "image"}])

        resp = await impl.GetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors", "index": "1"})
        ).get()
        self.assertEqual(file_response_path(resp), str(sidecar))

    async def test_out_of_range_index_falls_back_to_first(self):
        custom = self.previews_dir / "custom.png"
        custom.write_bytes(b"custom")
        self._link([{"file": "custom.png", "kind": "image"}])
        resp = await impl.GetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors", "index": "99"})
        ).get()
        self.assertEqual(file_response_path(resp), str(custom))

    async def test_non_numeric_index_falls_back_to_first(self):
        custom = self.previews_dir / "custom.png"
        custom.write_bytes(b"custom")
        self._link([{"file": "custom.png", "kind": "image"}])
        resp = await impl.GetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors", "index": "abc"})
        ).get()
        self.assertEqual(file_response_path(resp), str(custom))

    async def test_info_mode(self):
        custom = self.previews_dir / "custom.png"
        custom.write_bytes(b"custom")
        sidecar = self.write_sidecar(self.lora, ".jpg")
        self._link([{"file": "custom.png", "kind": "image"}])
        resp = await impl.GetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors", "info": "1"})
        ).get()
        self.assertEqual(resp.status, 200)
        body = await response_json(resp)

        self.assertEqual(body["kind"], "image")
        self.assertTrue(body["custom"])
        self.assertEqual(len(body["previews"]), 2)

        first, second = body["previews"]
        self.assertEqual(first["index"], 0)
        self.assertTrue(first["custom"])
        self.assertEqual(first["file"], "custom.png")
        self.assertTrue(first["token"])

        self.assertEqual(second["index"], 1)
        self.assertFalse(second["custom"])
        self.assertNotIn("file", second)
        self.assertTrue(second["token"])

    async def test_corrupt_links_file_is_500(self):
        path = self.preview_links_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[1,2,3]", encoding="utf-8")
        resp = await impl.GetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).get()
        self.assertEqual(resp.status, 500)


class SetLoraPreviewPostTests(EnvMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.lora = self.add_lora("demo.safetensors")

    async def test_missing_name_is_400(self):
        resp = await impl.SetLoraPreviewEndpoint(FakeRequest()).post()
        self.assertEqual(resp.status, 400)

    async def test_unknown_lora_is_404(self):
        resp = await impl.SetLoraPreviewEndpoint(
            FakeRequest(query={"name": "ghost.safetensors"})
        ).post()
        self.assertEqual(resp.status, 404)

    async def test_oversized_content_length_is_413(self):
        resp = await impl.SetLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            content_length=impl.MAX_PREVIEW_UPLOAD_BYTES + 1,
            post_data=FakePostData([FakeUpload("a.png", b"x")]),
        )).post()
        self.assertEqual(resp.status, 413)

    async def test_invalid_multipart_body_is_400(self):
        resp = await impl.SetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).post()
        self.assertEqual(resp.status, 400)

    async def test_missing_file_field_is_400(self):
        resp = await impl.SetLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            post_data=FakePostData([]),
        )).post()
        self.assertEqual(resp.status, 400)

    async def test_unsupported_extension_is_400(self):
        resp = await impl.SetLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            post_data=FakePostData([FakeUpload("notes.txt", b"hello")]),
        )).post()
        self.assertEqual(resp.status, 400)
        self.assertIn("No valid preview files", await response_body(resp))

    async def test_image_upload_saved_and_linked(self):
        resp = await impl.SetLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            post_data=FakePostData([FakeUpload("photo.png", b"\x89PNGdata")]),
        )).post()
        self.assertEqual(resp.status, 200)
        body = await response_json(resp)
        self.assertEqual(body["name"], "demo.safetensors")
        self.assertEqual(len(body["files"]), 1)

        file_name = body["files"][0]["file"]
        self.assertEqual(body["files"][0]["kind"], "image")
        self.assertTrue(file_name.endswith(".png"))
        self.assertTrue((self.previews_dir / file_name).is_file())

        links = self.read_json_store("preview_links.json")
        link = links["demo.safetensors"]
        self.assertEqual(link["files"], [{"file": file_name, "kind": "image"}])
        # legacy mirror keys track the most recent upload
        self.assertEqual(link["file"], file_name)
        self.assertEqual(link["kind"], "image")

    async def test_video_upload_kind(self):
        resp = await impl.SetLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            post_data=FakePostData([FakeUpload("clip.mp4", b"video")]),
        )).post()
        self.assertEqual(resp.status, 200)
        body = await response_json(resp)
        self.assertEqual(body["files"][0]["kind"], "video")

    async def test_multiple_uploads_appended_in_order(self):
        resp = await impl.SetLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            post_data=FakePostData([
                FakeUpload("a.png", b"1"),
                FakeUpload("b.webp", b"2"),
            ]),
        )).post()
        self.assertEqual(resp.status, 200)
        body = await response_json(resp)
        self.assertEqual([f["kind"] for f in body["files"]], ["image", "image"])
        self.assertTrue(body["files"][0]["file"] != body["files"][1]["file"])

        links = self.read_json_store("preview_links.json")
        files = links["demo.safetensors"]["files"]
        self.assertEqual(len(files), 2)
        self.assertEqual(links["demo.safetensors"]["file"], files[-1]["file"])

    async def test_upload_appends_to_existing_files(self):
        self.previews_dir.mkdir(parents=True, exist_ok=True)
        existing = self.previews_dir / "old.png"
        existing.write_bytes(b"old")
        self.write_json_store("preview_links.json", {"demo.safetensors": {
            "files": [{"file": "old.png", "kind": "image"}],
        }})
        resp = await impl.SetLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            post_data=FakePostData([FakeUpload("new.jpg", b"new")]),
        )).post()
        self.assertEqual(resp.status, 200)
        links = self.read_json_store("preview_links.json")
        self.assertEqual(len(links["demo.safetensors"]["files"]), 2)

    async def test_streamed_oversize_upload_rejected(self):
        original = impl.MAX_PREVIEW_UPLOAD_BYTES
        impl.MAX_PREVIEW_UPLOAD_BYTES = 10
        self.addCleanup(setattr, impl, "MAX_PREVIEW_UPLOAD_BYTES", original)

        resp = await impl.SetLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            post_data=FakePostData([FakeUpload("big.png", b"x" * 11)]),
        )).post()
        self.assertEqual(resp.status, 400)
        self.assertIn("No valid preview files", await response_body(resp))
        # no leftover temp files in the previews dir
        self.previews_dir.mkdir(parents=True, exist_ok=True)
        self.assertEqual(list(self.previews_dir.iterdir()), [])

    async def test_save_failure_is_500(self):
        original = impl.save_preview_links

        def boom(links):
            raise OSError("disk full")

        impl.save_preview_links = boom
        self.addCleanup(setattr, impl, "save_preview_links", original)

        resp = await impl.SetLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            post_data=FakePostData([FakeUpload("a.png", b"x")]),
        )).post()
        self.assertEqual(resp.status, 500)
        # the uploaded file must not be orphaned on disk
        self.previews_dir.mkdir(parents=True, exist_ok=True)
        self.assertEqual(list(self.previews_dir.iterdir()), [])

    async def test_upload_uses_user_directory_default_without_env(self):
        os.environ.pop(impl.PREVIEWS_DIR_ENV_VAR, None)
        resp = await impl.SetLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            post_data=FakePostData([FakeUpload("photo.png", b"img")]),
        )).post()
        self.assertEqual(resp.status, 200)
        body = await response_json(resp)
        file_name = body["files"][0]["file"]
        default_dir = self.root / "magik_extended_lora_loader" / "previews"
        self.assertTrue((default_dir / file_name).is_file())


class SetLoraPreviewDeleteTests(EnvMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.lora = self.add_lora("demo.safetensors")
        self.previews_dir.mkdir(parents=True, exist_ok=True)

    async def test_missing_name_is_400(self):
        resp = await impl.SetLoraPreviewEndpoint(FakeRequest()).delete()
        self.assertEqual(resp.status, 400)

    async def test_missing_link_is_404(self):
        resp = await impl.SetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).delete()
        self.assertEqual(resp.status, 404)

    async def test_delete_all_removes_files_and_links(self):
        f1 = self.previews_dir / "a.png"
        f1.write_bytes(b"1")
        f2 = self.previews_dir / "b.mp4"
        f2.write_bytes(b"2")
        self.write_json_store("preview_links.json", {"demo.safetensors": {
            "files": [{"file": "a.png", "kind": "image"}, {"file": "b.mp4", "kind": "video"}],
            "file": "b.mp4",
            "kind": "video",
        }})
        resp = await impl.SetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors"})
        ).delete()
        self.assertEqual(resp.status, 200)
        self.assertEqual(await response_json(resp), {"name": "demo.safetensors"})
        self.assertFalse(f1.exists())
        self.assertFalse(f2.exists())
        self.assertEqual(self.read_json_store("preview_links.json"), {})

    async def test_delete_single_file(self):
        keep = self.previews_dir / "keep.png"
        keep.write_bytes(b"keep")
        drop = self.previews_dir / "drop.png"
        drop.write_bytes(b"drop")
        self.write_json_store("preview_links.json", {"demo.safetensors": {
            "files": [{"file": "keep.png", "kind": "image"}, {"file": "drop.png", "kind": "image"}],
        }})
        resp = await impl.SetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors", "file": "drop.png"})
        ).delete()
        self.assertEqual(resp.status, 200)
        self.assertFalse(drop.exists())
        self.assertTrue(keep.exists())
        links = self.read_json_store("preview_links.json")
        self.assertEqual(links["demo.safetensors"]["files"], [{"file": "keep.png", "kind": "image"}])

    async def test_delete_legacy_file_clears_mirror_keys(self):
        f = self.previews_dir / "only.png"
        f.write_bytes(b"x")
        self.write_json_store("preview_links.json", {"demo.safetensors": {
            "file": "only.png",
            "kind": "image",
        }})
        resp = await impl.SetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors", "file": "only.png"})
        ).delete()
        self.assertEqual(resp.status, 200)
        self.assertFalse(f.exists())
        self.assertEqual(self.read_json_store("preview_links.json"), {})

    async def test_delete_unknown_file_is_404(self):
        self.write_json_store("preview_links.json", {"demo.safetensors": {
            "files": [{"file": "a.png", "kind": "image"}],
        }})
        resp = await impl.SetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors", "file": "zzz.png"})
        ).delete()
        self.assertEqual(resp.status, 404)

    async def test_delete_file_param_traversal_uses_basename(self):
        self.write_json_store("preview_links.json", {"demo.safetensors": {
            "files": [{"file": "a.png", "kind": "image"}],
        }})
        resp = await impl.SetLoraPreviewEndpoint(
            FakeRequest(query={"name": "demo.safetensors", "file": "../../etc/passwd"})
        ).delete()
        self.assertEqual(resp.status, 404)


class ReorderLoraPreviewTests(EnvMixin, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.add_lora("demo.safetensors")

    def _link(self, files):
        self.write_json_store("preview_links.json", {"demo.safetensors": {"files": files}})

    async def test_missing_name_is_400(self):
        resp = await impl.ReorderLoraPreviewEndpoint(FakeRequest()).post()
        self.assertEqual(resp.status, 400)

    async def test_invalid_json_is_400(self):
        resp = await impl.ReorderLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"}, json_error=True,
        )).post()
        self.assertEqual(resp.status, 400)

    async def test_files_not_a_list_is_400(self):
        resp = await impl.ReorderLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"}, json_payload={"files": "nope"},
        )).post()
        self.assertEqual(resp.status, 400)

    async def test_non_object_body_is_400(self):
        for payload in (["a"], "string", 42):
            with self.subTest(payload=payload):
                resp = await impl.ReorderLoraPreviewEndpoint(FakeRequest(
                    query={"name": "demo.safetensors"}, json_payload=payload,
                )).post()
                self.assertEqual(resp.status, 400)

    async def test_missing_link_is_404(self):
        resp = await impl.ReorderLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"}, json_payload={"files": ["a.png"]},
        )).post()
        self.assertEqual(resp.status, 404)

    async def test_reorder_puts_requested_files_first(self):
        self._link([
            {"file": "a.png", "kind": "image"},
            {"file": "b.png", "kind": "image"},
            {"file": "c.png", "kind": "image"},
        ])
        resp = await impl.ReorderLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            json_payload={"files": ["c.png", "a.png"]},
        )).post()
        self.assertEqual(resp.status, 200)
        links = self.read_json_store("preview_links.json")
        order = [f["file"] for f in links["demo.safetensors"]["files"]]
        self.assertEqual(order, ["c.png", "a.png", "b.png"])

    async def test_unknown_names_ignored(self):
        self._link([{"file": "a.png", "kind": "image"}])
        resp = await impl.ReorderLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            json_payload={"files": ["zzz.png"]},
        )).post()
        self.assertEqual(resp.status, 200)
        links = self.read_json_store("preview_links.json")
        order = [f["file"] for f in links["demo.safetensors"]["files"]]
        self.assertEqual(order, ["a.png"])

    async def test_empty_list_keeps_current_order(self):
        self._link([
            {"file": "a.png", "kind": "image"},
            {"file": "b.png", "kind": "image"},
        ])
        resp = await impl.ReorderLoraPreviewEndpoint(FakeRequest(
            query={"name": "demo.safetensors"},
            json_payload={"files": []},
        )).post()
        self.assertEqual(resp.status, 200)
        links = self.read_json_store("preview_links.json")
        order = [f["file"] for f in links["demo.safetensors"]["files"]]
        self.assertEqual(order, ["a.png", "b.png"])


class StackPresetsEndpointTests(EnvMixin, unittest.IsolatedAsyncioTestCase):
    async def test_get_empty_list(self):
        resp = await impl.StackPresetsEndpoint(FakeRequest()).get()
        self.assertEqual(resp.status, 200)
        self.assertEqual(await response_json(resp), {"presets": []})

    async def test_get_list_sorted_case_insensitively(self):
        self.write_json_store("stack_presets.json", {
            "b": {"loras": []}, "A": {"loras": []}, "c": {"loras": []},
        })
        resp = await impl.StackPresetsEndpoint(FakeRequest()).get()
        self.assertEqual(await response_json(resp), {"presets": ["A", "b", "c"]})

    async def test_get_one(self):
        self.write_json_store("stack_presets.json", {
            "mystack": {"description": "d", "loras": [{"lora_name": "a"}]},
        })
        resp = await impl.StackPresetsEndpoint(
            FakeRequest(query={"name": "mystack"})
        ).get()
        self.assertEqual(resp.status, 200)
        self.assertEqual(
            await response_json(resp),
            {"name": "mystack", "preset": {"description": "d", "loras": [{"lora_name": "a"}]}},
        )

    async def test_get_missing_is_404(self):
        resp = await impl.StackPresetsEndpoint(
            FakeRequest(query={"name": "nope"})
        ).get()
        self.assertEqual(resp.status, 404)

    async def test_get_corrupt_file_is_500(self):
        path = self.preset_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[1,2,3]", encoding="utf-8")
        resp = await impl.StackPresetsEndpoint(FakeRequest()).get()
        self.assertEqual(resp.status, 500)

    async def test_post_invalid_json_is_400(self):
        resp = await impl.StackPresetsEndpoint(FakeRequest(
            json_error=True,
        )).post()
        self.assertEqual(resp.status, 400)

    async def test_post_non_object_body_is_400(self):
        resp = await impl.StackPresetsEndpoint(FakeRequest(
            json_payload=[1, 2],
        )).post()
        self.assertEqual(resp.status, 400)

    async def test_post_missing_name_is_400(self):
        resp = await impl.StackPresetsEndpoint(FakeRequest(
            json_payload={"preset": {"loras": []}},
        )).post()
        self.assertEqual(resp.status, 400)

    async def test_post_too_long_name_is_400(self):
        resp = await impl.StackPresetsEndpoint(FakeRequest(
            json_payload={"name": "x" * 101, "preset": {"loras": []}},
        )).post()
        self.assertEqual(resp.status, 400)

    async def test_post_invalid_preset_is_400(self):
        resp = await impl.StackPresetsEndpoint(FakeRequest(
            json_payload={"name": "ok", "preset": {"loras": "nope"}},
        )).post()
        self.assertEqual(resp.status, 400)

    async def test_post_none_strength_stored_as_default(self):
        resp = await impl.StackPresetsEndpoint(FakeRequest(
            json_payload={"name": "s", "preset": {"loras": [{"strength_model": None}]}},
        )).post()
        self.assertEqual(resp.status, 200)
        saved = self.read_json_store("stack_presets.json")
        self.assertEqual(saved["s"]["loras"][0]["strength_model"], 1.0)

    async def test_post_non_finite_strength_stored_as_default(self):
        resp = await impl.StackPresetsEndpoint(FakeRequest(
            json_payload={"name": "s", "preset": {"loras": [{"strength_model": float("nan")}]}},
        )).post()
        self.assertEqual(resp.status, 200)
        saved = self.read_json_store("stack_presets.json")
        self.assertEqual(saved["s"]["loras"][0]["strength_model"], 1.0)

    async def test_post_valid_preset_is_saved(self):
        resp = await impl.StackPresetsEndpoint(FakeRequest(
            json_payload={
                "name": "  my stack  ",
                "preset": {"description": "d", "loras": [{"lora_name": "a.safetensors"}]},
            },
        )).post()
        self.assertEqual(resp.status, 200)
        self.assertEqual(await response_json(resp), {"name": "my stack"})

        saved = self.read_json_store("stack_presets.json")
        self.assertIn("my stack", saved)
        self.assertEqual(saved["my stack"]["loras"][0]["lora_name"], "a.safetensors")

    async def test_post_overwrites_existing(self):
        self.write_json_store("stack_presets.json", {"s": {"description": "old", "loras": []}})
        resp = await impl.StackPresetsEndpoint(FakeRequest(
            json_payload={"name": "s", "preset": {"description": "new", "loras": []}},
        )).post()
        self.assertEqual(resp.status, 200)
        saved = self.read_json_store("stack_presets.json")
        self.assertEqual(saved["s"]["description"], "new")

    async def test_post_save_failure_is_500(self):
        original = impl.save_stack_presets

        def boom(presets):
            raise OSError("disk full")

        impl.save_stack_presets = boom
        self.addCleanup(setattr, impl, "save_stack_presets", original)

        resp = await impl.StackPresetsEndpoint(FakeRequest(
            json_payload={"name": "s", "preset": {"loras": []}},
        )).post()
        self.assertEqual(resp.status, 500)

    async def test_delete_missing_name_is_400(self):
        resp = await impl.StackPresetsEndpoint(FakeRequest()).delete()
        self.assertEqual(resp.status, 400)

    async def test_delete_missing_preset_is_404(self):
        resp = await impl.StackPresetsEndpoint(
            FakeRequest(query={"name": "nope"})
        ).delete()
        self.assertEqual(resp.status, 404)

    async def test_delete_removes_preset(self):
        self.write_json_store("stack_presets.json", {
            "s": {"loras": []}, "other": {"loras": []},
        })
        resp = await impl.StackPresetsEndpoint(
            FakeRequest(query={"name": "s"})
        ).delete()
        self.assertEqual(resp.status, 200)
        self.assertEqual(await response_json(resp), {"name": "s"})
        saved = self.read_json_store("stack_presets.json")
        self.assertEqual(saved, {"other": {"loras": []}})

    async def test_delete_save_failure_is_500(self):
        self.write_json_store("stack_presets.json", {"s": {"loras": []}})
        original = impl.save_stack_presets

        def boom(presets):
            raise OSError("disk full")

        impl.save_stack_presets = boom
        self.addCleanup(setattr, impl, "save_stack_presets", original)

        resp = await impl.StackPresetsEndpoint(
            FakeRequest(query={"name": "s"})
        ).delete()
        self.assertEqual(resp.status, 500)


if __name__ == "__main__":
    unittest.main()