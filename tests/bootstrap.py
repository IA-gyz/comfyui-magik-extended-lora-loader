"""Shared test bootstrap for comfyui-magik-extended-lora-loader.

Installs lightweight stubs for the ComfyUI modules the pack imports at load
time (``folder_paths``, ``nodes``, ``server``), loads the pack as a package,
and provides helpers for isolated, hermetic tests.

The only real third-party dependency is ``aiohttp`` (part of ComfyUI core),
used as-is so responses behave like production. The ``nodes`` stub mirrors
``LoraLoaderModelOnly`` from ComfyUI 0.47.1 (verified read-only against the
core source).

No test may touch production ComfyUI or real user/previews directories:
``EnvMixin`` points every writable location at a temporary directory, and the
previews-dir environment variable is pinned process-wide at import time as a
safety net.
"""

import atexit
import importlib.util
import inspect
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent

PREVIEWS_DIR_ENV_VAR = "MAGIK_EXTENDED_LORA_PREVIEWS_DIR"


# ---------------------------------------------------------------------------
# folder_paths stub
# ---------------------------------------------------------------------------

class _FolderPathsStub:
    """Mutable stand-in for ComfyUI's ``folder_paths`` module."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.user_directory = None
        self.lora_dirs = []
        self.lora_files = {}
        self.fail_after_calls = None
        self.filename_list_calls = 0
        self.full_path_calls = []

    def get_user_directory(self):
        return self.user_directory

    def get_folder_paths(self, category):
        return list(self.lora_dirs)

    def get_filename_list(self, category):
        self.filename_list_calls += 1
        if (
            self.fail_after_calls is not None
            and self.filename_list_calls > self.fail_after_calls
        ):
            raise RuntimeError("folder scan failed")
        return sorted(self.lora_files)

    def get_full_path(self, category, name):
        self.full_path_calls.append((category, name))
        return self.lora_files.get(name)


folder_paths = _FolderPathsStub()
sys.modules["folder_paths"] = folder_paths


# ---------------------------------------------------------------------------
# nodes stub (LoraLoaderModelOnly interface verified against ComfyUI 0.47.1)
# ---------------------------------------------------------------------------

LOAD_CALLS = []


class LoraLoaderModelOnly:
    # When set, load_lora returns a model tagged with the LoRA name so tests
    # can observe that each load receives the previous load's output.
    patch_tag = None

    @classmethod
    def INPUT_TYPES(cls):
        # Mirrors ComfyUI 0.47.1: required-only, no "optional" key.
        return {"required": {
            "model": ("MODEL",),
            "lora_name": (folder_paths.get_filename_list("loras"),),
            "strength_model": ("FLOAT", {"default": 1.0, "min": -100.0, "max": 100.0, "step": 0.01}),
        }}

    def load_lora(self, model, clip, lora_name, strength_model, strength_clip):
        LOAD_CALLS.append({
            "model": model,
            "lora_name": lora_name,
            "strength_model": strength_model,
            "strength_clip": strength_clip,
            "clip": clip,
        })
        if self.patch_tag is not None:
            return (f"{model}+{lora_name}", clip)
        return (model, clip)


nodes_stub = types.ModuleType("nodes")
nodes_stub.LoraLoaderModelOnly = LoraLoaderModelOnly
sys.modules["nodes"] = nodes_stub


# ---------------------------------------------------------------------------
# server stub (PromptServer route registration)
# ---------------------------------------------------------------------------

ROUTES = {}


class _RoutesStub:
    def view(self, path):
        def decorator(cls):
            ROUTES[path] = cls
            return cls
        return decorator


class _InstanceStub:
    routes = _RoutesStub()


class PromptServer:
    instance = _InstanceStub()


server_stub = types.ModuleType("server")
server_stub.PromptServer = PromptServer
sys.modules["server"] = server_stub


# ---------------------------------------------------------------------------
# Pack loading (as a package, so the relative import in __init__.py works)
# ---------------------------------------------------------------------------

def _load_pack():
    spec = importlib.util.spec_from_file_location(
        "magik_extended_lora_loader",
        REPO_ROOT / "__init__.py",
        submodule_search_locations=[str(REPO_ROOT)],
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["magik_extended_lora_loader"] = module
    spec.loader.exec_module(module)
    return module


pack = _load_pack()
impl = pack.magik_extended_lora_loader


# ---------------------------------------------------------------------------
# Process-wide safety net + per-test isolation
# ---------------------------------------------------------------------------

_process_tmp = tempfile.TemporaryDirectory(prefix="magik-ell-bootstrap-")
atexit.register(_process_tmp.cleanup)

folder_paths.user_directory = _process_tmp.name
os.environ.setdefault(PREVIEWS_DIR_ENV_VAR, os.path.join(_process_tmp.name, "previews"))


class EnvMixin:
    """Points all writable locations at a fresh temporary directory."""

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory(prefix="magik-ell-test-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

        self._prev_env = os.environ.get(PREVIEWS_DIR_ENV_VAR)
        folder_paths.reset()
        folder_paths.user_directory = str(self.root)
        self.previews_dir = self.root / "previews"
        os.environ[PREVIEWS_DIR_ENV_VAR] = str(self.previews_dir)
        LOAD_CALLS.clear()
        LoraLoaderModelOnly.patch_tag = None
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self._prev_env is None:
            os.environ.pop(PREVIEWS_DIR_ENV_VAR, None)
        else:
            os.environ[PREVIEWS_DIR_ENV_VAR] = self._prev_env

    # -- fixture helpers ----------------------------------------------------

    def add_lora(self, name, directory=None):
        """Register a LoRA in the stub and create an empty file for it."""
        directory = Path(directory) if directory else self.root / "loras"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(b"0" * 16)
        folder_paths.lora_files[name] = str(path)
        if str(directory) not in folder_paths.lora_dirs:
            folder_paths.lora_dirs.append(str(directory))
        return path

    def write_sidecar(self, lora_path, ext=".png", data=b"img"):
        sidecar = Path(str(lora_path).rsplit(".", 1)[0] + ext)
        sidecar.write_bytes(data)
        return sidecar

    def write_json_store(self, filename, data):
        path = self.root / "magik_extended_lora_loader" / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def read_json_store(self, filename):
        path = self.root / "magik_extended_lora_loader" / filename
        return json.loads(path.read_text(encoding="utf-8"))

    def preset_file(self):
        return self.root / "magik_extended_lora_loader" / "stack_presets.json"

    def preview_links_file(self):
        return self.root / "magik_extended_lora_loader" / "preview_links.json"


# ---------------------------------------------------------------------------
# Fake request objects for endpoint tests
# ---------------------------------------------------------------------------

class FakeRequest:
    def __init__(self, query=None, content_length=None, post_data=None,
                 json_payload=None, json_error=False):
        self.query = dict(query or {})
        self.content_length = content_length
        self._post_data = post_data
        self._json_payload = json_payload
        self._json_error = json_error

    async def post(self):
        if self._post_data is None:
            raise ValueError("no multipart body")
        return self._post_data

    async def json(self):
        if self._json_error:
            raise ValueError("invalid JSON")
        return self._json_payload


class FakeUpload:
    def __init__(self, filename, data=b""):
        self.filename = filename
        self.file = io.BytesIO(data)


class FakePostData:
    def __init__(self, uploads):
        self._uploads = list(uploads)

    def getall(self, key):
        return list(self._uploads) if key == "file" else []


def make_endpoint(endpoint_cls, **request_kwargs):
    return endpoint_cls(FakeRequest(**request_kwargs))


# ---------------------------------------------------------------------------
# Response helpers (tolerant of aiohttp version differences)
# ---------------------------------------------------------------------------

async def response_body(response):
    text = response.text
    if callable(text):
        text = text()
        if inspect.isawaitable(text):
            text = await text
    return text


async def response_json(response):
    return json.loads(await response_body(response))


def file_response_path(response):
    path = getattr(response, "_path", None)
    if path is None:
        writer = getattr(response, "_payload_writer", None)
        path = getattr(writer, "_path", None) if writer is not None else None
    return str(path) if path is not None else None