# Cloned from the user-supplied Extended LoRA Loader.
import hashlib
import json
import logging
import math
import os
import tempfile
import threading
import uuid

import folder_paths
from aiohttp import web
from nodes import LoraLoaderModelOnly
from server import PromptServer

STACK_PRESETS_FILENAME = "stack_presets.json"
MAX_PRESET_NAME_LENGTH = 100
STACK_PRESETS_LOCK = threading.Lock()
PREVIEW_LINKS_FILENAME = "preview_links.json"
PREVIEWS_DIR_ENV_VAR = "MAGIK_EXTENDED_LORA_PREVIEWS_DIR"
STRENGTH_DEFAULT = 1.0
STRENGTH_MIN = -100.0
STRENGTH_MAX = 100.0
FALSE_STRINGS = ("false", "0", "no", "off")
PREVIEW_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
PREVIEW_VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".m4v"}
MAX_PREVIEW_UPLOAD_BYTES = 64 * 1024 * 1024
PREVIEW_LINKS_LOCK = threading.Lock()


def _data_dir():
    try:
        base = folder_paths.get_user_directory()
    except Exception:
        base = None

    if not base:
        base = os.path.dirname(os.path.abspath(__file__))

    return os.path.join(base, "magik_extended_lora_loader")


def _stack_presets_path():
    return os.path.join(_data_dir(), STACK_PRESETS_FILENAME)


def _is_within_directory(base_dir, path):
    if not base_dir or not path:
        return False

    real_base = os.path.realpath(base_dir)
    real_path = os.path.realpath(path)

    try:
        return os.path.commonpath((real_base, real_path)) == real_base
    except ValueError:
        return False


def _is_within_loras_folder(path):
    for base in folder_paths.get_folder_paths("loras"):
        if _is_within_directory(base, path):
            return True

    return False


def load_stack_presets():
    path = _stack_presets_path()
    if not os.path.exists(path):
        return {}

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError("stack presets file must contain a JSON object")

    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)}


def save_stack_presets(presets):
    path = _stack_presets_path()
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(presets, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def _preview_links_path():
    return os.path.join(_data_dir(), PREVIEW_LINKS_FILENAME)


def _previews_dir():
    override = os.environ.get(PREVIEWS_DIR_ENV_VAR)
    if override:
        return override
    return os.path.join(_data_dir(), "previews")


def load_preview_links():
    path = _preview_links_path()
    if not os.path.exists(path):
        return {}

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError("preview links file must contain a JSON object")

    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)}


def save_preview_links(links):
    path = _preview_links_path()
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(links, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def _sidecar_cover_paths(full_lora_path):
    clean_base_path = os.path.splitext(full_lora_path)[0]
    possible_extensions = [
        ".png", ".jpg", ".jpeg", ".webp", ".gif",
        ".PNG", ".JPG", ".JPEG", ".WEBP", ".GIF",
    ]

    paths = []
    seen_real_paths = set()
    for ext in possible_extensions:
        img_path = clean_base_path + ext
        if os.path.exists(img_path):
            # Case-insensitive filesystems make .png and .PNG resolve to the
            # same file; keep the first match only.
            real_path = os.path.realpath(img_path)
            if real_path not in seen_real_paths:
                seen_real_paths.add(real_path)
                paths.append(img_path)

    return paths


def _sidecar_cover_path(full_lora_path):
    paths = _sidecar_cover_paths(full_lora_path)
    return paths[0] if paths else None


def _linked_preview_files(link):
    files = link.get("files") if isinstance(link, dict) else None

    if not isinstance(files, list):
        legacy_file = link.get("file") if isinstance(link, dict) else None
        files = [{"file": legacy_file, "kind": link.get("kind")}] if legacy_file else []

    result = []
    for item in files:
        if not isinstance(item, dict):
            continue
        file_name = os.path.basename(str(item.get("file", "")))
        if not file_name:
            continue
        kind = item.get("kind")
        result.append((file_name, kind if kind in ("image", "video") else "image"))

    return result


def _resolve_previews(lora_name, full_lora_path):
    with PREVIEW_LINKS_LOCK:
        links = load_preview_links()

    previews = []
    link = links.get(lora_name)

    if isinstance(link, dict):
        for file_name, kind in _linked_preview_files(link):
            preview_path = os.path.join(_previews_dir(), file_name)
            if _is_within_directory(_previews_dir(), preview_path) and os.path.isfile(preview_path):
                previews.append((preview_path, kind, True))

    for sidecar in _sidecar_cover_paths(full_lora_path):
        if all(path != sidecar for path, _, _ in previews):
            previews.append((sidecar, "image", False))

    return previews


def _preview_token(path):
    try:
        st = os.stat(path)
        return f"{st.st_mtime_ns:x}-{st.st_size:x}"
    except OSError:
        return "0"


def _coerce_strength(value):
    """Parse a LoRA strength: invalid, None, or non-finite values fall back to
    the default; finite values are clamped to the strength widget's range."""
    try:
        strength = float(value)
    except (TypeError, ValueError):
        return STRENGTH_DEFAULT
    if not math.isfinite(strength):
        return STRENGTH_DEFAULT
    return max(STRENGTH_MIN, min(STRENGTH_MAX, strength))


def _coerce_flag(value):
    """Normalize an enabled/export flag exactly as the node runtime interprets
    it: string forms are parsed, everything else uses truthiness."""
    if isinstance(value, str):
        return value.strip().lower() not in FALSE_STRINGS
    return bool(value)


def _clean_preset_name(value):
    name = str(value).strip() if value is not None else ""
    if not name or len(name) > MAX_PRESET_NAME_LENGTH:
        return ""
    return name


def _sanitize_stack_preset(data):
    if not isinstance(data, dict):
        raise ValueError("preset must be an object")

    loras = data.get("loras")
    if not isinstance(loras, list):
        raise ValueError("'loras' must be a list")

    clean_loras = []
    for entry in loras:
        if not isinstance(entry, dict):
            continue

        strength = _coerce_strength(entry.get("strength_model"))

        clean_entry = {
            "enabled": _coerce_flag(entry.get("enabled", True)),
            "export": _coerce_flag(entry.get("export", True)),
            "lora_name": entry.get("lora_name") if isinstance(entry.get("lora_name"), str) else "",
            "strength_model": strength,
            "description": entry.get("description") if isinstance(entry.get("description"), str) else "",
            "triggers": entry.get("triggers") if isinstance(entry.get("triggers"), str) else "",
        }

        for height_key in ("desc_height", "trig_height"):
            height = entry.get(height_key)
            if isinstance(height, (int, float)) and not isinstance(height, bool) and height > 0:
                clean_entry[height_key] = height

        clean_loras.append(clean_entry)

    description = data.get("description")
    return {
        "description": description if isinstance(description, str) else "",
        "loras": clean_loras,
    }


class MagikExtendedLoraLoader(LoraLoaderModelOnly):
    CATEGORY = "Magik/Loaders"

    @classmethod
    def INPUT_TYPES(s):
        orig_types = LoraLoaderModelOnly.INPUT_TYPES()

        loras = [""]
        try:
            loras += [x for x in folder_paths.get_filename_list("loras") if isinstance(x, str) and x]
        except Exception:
            pass

        required = {
            "model": orig_types["required"]["model"],
            "lora_template": (loras, {"default": ""}),
            "lora_list": ("STRING", {"default": "[]", "multiline": True}),
        }

        optional = {}
        if "optional" in orig_types:
            optional.update(orig_types["optional"])

        optional["text_prompt"] = ("STRING", {"forceInput": True, "default": ""})

        return {
            "required": required,
            "optional": optional,
        }

    RETURN_TYPES = ("MODEL", "STRING", "STRING")
    RETURN_NAMES = ("MODEL", "text_prompt", "export")
    FUNCTION = "load_lora_multi_extended"

    def _clean_text(self, value):
        value = str(value).strip() if value is not None else ""
        if value in ("[object Object]", "undefined", "null"):
            return ""
        return value

    def _parse_lora_list(self, raw_value):
        if not raw_value:
            return []

        if isinstance(raw_value, list):
            return raw_value

        if isinstance(raw_value, dict):
            return []

        try:
            parsed = json.loads(raw_value)
        except (ValueError, TypeError):
            return []

        if not isinstance(parsed, list):
            return []

        return parsed

    def _standard_load_lora(self, model, lora_name, strength_model):
        patched_model, _ = super().load_lora(
            model=model,
            clip=None,
            lora_name=lora_name,
            strength_model=strength_model,
            strength_clip=0.0,
        )
        return patched_model

    def load_lora_multi_extended(self, model, lora_template="", lora_list="[]", text_prompt=""):
        current_model = model
        prompt_parts = []
        export_parts = []

        cleaned_prompt = self._clean_text(text_prompt)
        if cleaned_prompt:
            prompt_parts.append(cleaned_prompt)

        entries = self._parse_lora_list(lora_list)

        for entry in entries:
            if not isinstance(entry, dict):
                continue

            enabled = _coerce_flag(entry.get("enabled", True))

            lora_name = self._clean_text(entry.get("lora_name", ""))
            if not enabled or not lora_name:
                continue

            strength_model = _coerce_strength(entry.get("strength_model"))
            export_enabled = _coerce_flag(entry.get("export", True))

            full_lora_path = folder_paths.get_full_path("loras", lora_name)
            if (
                not full_lora_path
                or not os.path.exists(full_lora_path)
                or not _is_within_loras_folder(full_lora_path)
            ):
                logging.warning("MagikExtendedLoraLoader: skipping missing LoRA: %s", lora_name)
                continue

            current_model = self._standard_load_lora(
                model=current_model,
                lora_name=lora_name,
                strength_model=strength_model,
            )

            triggers = self._clean_text(entry.get("triggers", ""))
            if triggers:
                prompt_parts.append(triggers)

            if export_enabled:
                export_parts.append(f"{lora_name}-{strength_model}")

        return (current_model, "\n".join(prompt_parts), "_".join(export_parts))


@PromptServer.instance.routes.view("/magik_extended_lora_loader/get_lora_cover")
class GetLoraCoverEndpoint(web.View):
    async def get(self):
        lora_name = self.request.query.get("name", "")
        if not lora_name:
            return web.Response(status=400, text="Missing 'name'")

        lora_name = os.path.normpath(lora_name.replace("\\", "/"))
        full_lora_path = folder_paths.get_full_path("loras", lora_name)

        if (
            not full_lora_path
            or not os.path.exists(full_lora_path)
            or not _is_within_loras_folder(full_lora_path)
        ):
            return web.Response(status=404, text="LoRA not found")

        sidecar = _sidecar_cover_path(full_lora_path)
        if sidecar:
            response = web.FileResponse(sidecar)
            response.headers["Cache-Control"] = "public, max-age=86400"
            return response

        return web.Response(status=404, text="No cover")


@PromptServer.instance.routes.view("/magik_extended_lora_loader/get_lora_link")
class GetLoraLinkEndpoint(web.View):
    async def get(self):
        lora_name = self.request.query.get("name", "")
        if not lora_name:
            return web.Response(status=400, text="Missing 'name'")

        lora_name = os.path.normpath(lora_name.replace("\\", "/"))
        full_lora_path = folder_paths.get_full_path("loras", lora_name)

        if (
            not full_lora_path
            or not os.path.exists(full_lora_path)
            or not _is_within_loras_folder(full_lora_path)
        ):
            return web.Response(status=404, text="LoRA not found")

        clean_base_path = os.path.splitext(full_lora_path)[0]
        link_extensions = [".url", ".URL"]

        for ext in link_extensions:
            link_path = clean_base_path + ext
            if os.path.exists(link_path):
                try:
                    with open(link_path, "r", encoding="utf-8") as f:
                        content = f.read()

                    for line in content.splitlines():
                        line = line.strip()
                        if line.startswith("URL="):
                            url = line[4:].strip()
                            return web.json_response({"url": url})

                    return web.Response(status=404, text="URL not found in shortcut")
                except Exception as e:
                    return web.Response(status=500, text=f"Error reading shortcut: {str(e)}")

        return web.Response(status=404, text="No shortcut found")


@PromptServer.instance.routes.view("/magik_extended_lora_loader/get_lora_preview")
class GetLoraPreviewEndpoint(web.View):
    async def get(self):
        lora_name = self.request.query.get("name", "")
        if not lora_name:
            return web.Response(status=400, text="Missing 'name'")

        lora_name = os.path.normpath(lora_name.replace("\\", "/"))
        full_lora_path = folder_paths.get_full_path("loras", lora_name)

        if (
            not full_lora_path
            or not os.path.exists(full_lora_path)
            or not _is_within_loras_folder(full_lora_path)
        ):
            return web.Response(status=404, text="LoRA not found")

        try:
            previews = _resolve_previews(lora_name, full_lora_path)
        except Exception as e:
            return web.Response(status=500, text=f"Failed to read preview links: {e}")

        if self.request.query.get("info"):
            previews_info = []
            for i, (path, kind, custom) in enumerate(previews):
                info = {
                    "index": i,
                    "kind": kind,
                    "custom": custom,
                    "token": _preview_token(path),
                }
                if custom:
                    info["file"] = os.path.basename(path)
                previews_info.append(info)

            return web.json_response({
                "previews": previews_info,
                "kind": previews[0][1] if previews else None,
                "custom": previews[0][2] if previews else False,
            })

        chosen = None
        index_param = self.request.query.get("index")

        if index_param is not None:
            try:
                index = int(index_param)
                if 0 <= index < len(previews):
                    chosen = previews[index]
            except ValueError:
                pass

        if chosen is None and previews:
            chosen = previews[0]

        if chosen:
            response = web.FileResponse(chosen[0])
            response.headers["Cache-Control"] = "public, max-age=86400"
            return response

        return web.Response(status=404, text="No preview")


@PromptServer.instance.routes.view("/magik_extended_lora_loader/set_lora_preview")
class SetLoraPreviewEndpoint(web.View):
    async def post(self):
        lora_name = self.request.query.get("name", "")
        if not lora_name:
            return web.Response(status=400, text="Missing 'name'")

        lora_name = os.path.normpath(lora_name.replace("\\", "/"))
        full_lora_path = folder_paths.get_full_path("loras", lora_name)

        if (
            not full_lora_path
            or not os.path.exists(full_lora_path)
            or not _is_within_loras_folder(full_lora_path)
        ):
            return web.Response(status=404, text="LoRA not found")

        # Reject oversized uploads before parsing the multipart body, so
        # aiohttp never buffers an oversized request (restored from GitHub).
        if self.request.content_length and self.request.content_length > MAX_PREVIEW_UPLOAD_BYTES:
            return web.Response(status=413, text="Preview file too large")

        try:
            post_data = await self.request.post()
        except Exception:
            return web.Response(status=400, text="Invalid multipart body")

        uploads = post_data.getall("file")
        if not uploads:
            return web.Response(status=400, text="Missing 'file' field(s)")

        uploaded_links = []
        previews_dir = _previews_dir()
        try:
            os.makedirs(previews_dir, exist_ok=True)
        except OSError as e:
            return web.Response(status=500, text=f"Failed to create previews directory: {e}")

        for upload in uploads:
            if not getattr(upload, "filename", ""):
                continue

            ext = os.path.splitext(upload.filename)[1].lower()
            if ext in PREVIEW_IMAGE_EXTENSIONS:
                kind = "image"
            elif ext in PREVIEW_VIDEO_EXTENSIONS:
                kind = "video"
            else:
                continue

            digest = hashlib.sha1(lora_name.encode("utf-8")).hexdigest()[:16]
            unique_id = uuid.uuid4().hex[:8]
            safe_name = f"{digest}_{unique_id}{ext}"

            target_path = os.path.join(previews_dir, safe_name)

            fd, tmp_path = tempfile.mkstemp(dir=previews_dir, suffix=".tmp")
            try:
                written = 0
                with os.fdopen(fd, "wb") as f:
                    while True:
                        chunk = upload.file.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > MAX_PREVIEW_UPLOAD_BYTES:
                            raise ValueError(f"Preview file '{upload.filename}' too large")
                        f.write(chunk)
                os.replace(tmp_path, target_path)
                uploaded_links.append({"file": safe_name, "kind": kind})
            except Exception as e:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                logging.warning("Failed to save uploaded preview %s: %s", upload.filename, e)
                continue

        if not uploaded_links:
            return web.Response(status=400, text="No valid preview files were uploaded")

        try:
            with PREVIEW_LINKS_LOCK:
                links = load_preview_links()
                link = links.get(lora_name)
                if not isinstance(link, dict):
                    link = {}
                files = link.get("files")
                if not isinstance(files, list):
                    legacy_file = link.get("file")
                    files = [{"file": legacy_file, "kind": link.get("kind")}] if legacy_file else []

                files.extend(uploaded_links)
                link["files"] = files
                link["file"] = uploaded_links[-1]["file"]
                link["kind"] = uploaded_links[-1]["kind"]

                links[lora_name] = link
                save_preview_links(links)
        except Exception as e:
            # Links could not be persisted; do not leave orphaned files behind.
            for uploaded_link in uploaded_links:
                orphan_path = os.path.join(previews_dir, uploaded_link["file"])
                if _is_within_directory(previews_dir, orphan_path):
                    try:
                        os.remove(orphan_path)
                    except OSError:
                        pass
            return web.Response(status=500, text=f"Failed to save preview links: {e}")

        return web.json_response({"name": lora_name, "files": uploaded_links})

    async def delete(self):
        # Unlike the read/upload endpoints, deletion intentionally does not
        # require the LoRA file to still exist: links must stay removable
        # after a LoRA has been deleted from disk.
        lora_name = self.request.query.get("name", "")
        if not lora_name:
            return web.Response(status=400, text="Missing 'name'")

        file_to_remove = self.request.query.get("file")
        if file_to_remove:
            file_to_remove = os.path.basename(file_to_remove)

        try:
            with PREVIEW_LINKS_LOCK:
                links = load_preview_links()
                link = links.get(lora_name)

                if not isinstance(link, dict):
                    return web.Response(status=404, text="Preview link not found")

                if file_to_remove:
                    files = link.get("files")
                    if not isinstance(files, list):
                        legacy_file = link.get("file")
                        files = [{"file": legacy_file, "kind": link.get("kind")}] if legacy_file else []
                    
                    new_files = [f for f in files if isinstance(f, dict) and f.get("file") != file_to_remove]
                    
                    if len(new_files) == len(files):
                        return web.Response(status=404, text="File not found in previews")
                    
                    link["files"] = new_files
                    
                    if link.get("file") == file_to_remove:
                        link.pop("file", None)
                        link.pop("kind", None)
                        
                    if not new_files and not link.get("file"):
                        links.pop(lora_name, None)
                    else:
                        links[lora_name] = link
                    
                    save_preview_links(links)
                    
                    preview_path = os.path.join(_previews_dir(), file_to_remove)
                    if _is_within_directory(_previews_dir(), preview_path) and os.path.isfile(preview_path):
                        try:
                            os.remove(preview_path)
                        except OSError:
                            pass
                else:
                    link = links.pop(lora_name, None)
                    save_preview_links(links)
                    if isinstance(link, dict):
                        for file_name, _kind in _linked_preview_files(link):
                            preview_path = os.path.join(_previews_dir(), file_name)
                            if _is_within_directory(_previews_dir(), preview_path) and os.path.isfile(preview_path):
                                try:
                                    os.remove(preview_path)
                                except OSError:
                                    pass
        except Exception as e:
            return web.Response(status=500, text=f"Failed to update preview links: {e}")

        return web.json_response({"name": lora_name})


@PromptServer.instance.routes.view("/magik_extended_lora_loader/reorder_lora_preview")
class ReorderLoraPreviewEndpoint(web.View):
    async def post(self):
        lora_name = self.request.query.get("name", "")
        if not lora_name:
            return web.Response(status=400, text="Missing 'name'")
        
        lora_name = os.path.normpath(lora_name.replace("\\", "/"))
        
        try:
            payload = await self.request.json()
        except Exception:
            return web.Response(status=400, text="Invalid JSON body")
        
        if not isinstance(payload, dict):
            return web.Response(status=400, text="Body must be an object")

        files = payload.get("files")
        if not isinstance(files, list):
            return web.Response(status=400, text="'files' must be a list")
        
        try:
            with PREVIEW_LINKS_LOCK:
                links = load_preview_links()
                link = links.get(lora_name)
                if not isinstance(link, dict):
                    return web.Response(status=404, text="Preview link not found")
                
                current_files = link.get("files")
                if not isinstance(current_files, list):
                    current_files = []
                
                file_map = {f.get("file"): f for f in current_files if isinstance(f, dict)}
                
                new_files = []
                for f_name in files:
                    if f_name in file_map:
                        new_files.append(file_map[f_name])
                
                for f in current_files:
                    if isinstance(f, dict) and f not in new_files:
                        new_files.append(f)
                
                link["files"] = new_files
                links[lora_name] = link
                save_preview_links(links)
        except Exception as e:
            return web.Response(status=500, text=f"Failed to reorder previews: {e}")
        
        return web.json_response({"name": lora_name})


@PromptServer.instance.routes.view("/magik_extended_lora_loader/stack_presets")
class StackPresetsEndpoint(web.View):
    async def get(self):
        try:
            with STACK_PRESETS_LOCK:
                presets = load_stack_presets()
        except Exception as e:
            return web.Response(status=500, text=f"Failed to read presets: {e}")

        name = self.request.query.get("name")
        if name is None:
            return web.json_response({"presets": sorted(presets.keys(), key=str.lower)})

        if name not in presets:
            return web.Response(status=404, text="Preset not found")

        return web.json_response({"name": name, "preset": presets[name]})

    async def post(self):
        try:
            payload = await self.request.json()
        except Exception:
            return web.Response(status=400, text="Invalid JSON body")

        if not isinstance(payload, dict):
            return web.Response(status=400, text="Body must be an object")

        name = _clean_preset_name(payload.get("name"))
        if not name:
            return web.Response(
                status=400,
                text=f"Preset name is required (max {MAX_PRESET_NAME_LENGTH} characters)",
            )

        try:
            preset = _sanitize_stack_preset(payload.get("preset"))
        except ValueError as e:
            return web.Response(status=400, text=str(e))

        try:
            with STACK_PRESETS_LOCK:
                presets = load_stack_presets()
                presets[name] = preset
                save_stack_presets(presets)
        except Exception as e:
            return web.Response(status=500, text=f"Failed to save preset: {e}")

        return web.json_response({"name": name})

    async def delete(self):
        name = self.request.query.get("name", "")
        if not name:
            return web.Response(status=400, text="Missing 'name'")

        try:
            with STACK_PRESETS_LOCK:
                presets = load_stack_presets()
                if name not in presets:
                    return web.Response(status=404, text="Preset not found")

                del presets[name]
                save_stack_presets(presets)
        except Exception as e:
            return web.Response(status=500, text=f"Failed to delete preset: {e}")

        return web.json_response({"name": name})