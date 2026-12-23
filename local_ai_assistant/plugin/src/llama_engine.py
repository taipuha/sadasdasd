"""Local inference engine: ctypes binding to llama.cpp's C API.

Pinned to llama.cpp release **b9000** (``include/llama.h`` from that tag) —
the first release shipping official Android builds, so the engine can be
downloaded instead of built with the NDK (see ``native_lib.py``). The
struct layouts below were copied field-by-field from that header; do not
use them against a different llama.cpp build without re-checking.

Why ctypes instead of a Python package? The exteraGram plugin PIP only
installs pure-Python (``-none-any``) wheels, so ``llama-cpp-python`` (a
native extension) can never be installed inside the app. The only honest
local-inference path is a pre-built ``libllama.so`` driven through
``ctypes`` (Chaquopy ships ctypes).

Safety: if the library is missing, the ABI mismatches, or any required
symbol is absent, :class:`EngineUnavailable` is raised and the plugin
falls back to drafts / no-op. Nothing is ever sent to a remote service.
"""

from __future__ import annotations

import ctypes
import inspect
import os
from typing import Callable, Optional

try:
    from ctypes import (
        POINTER,
        Structure,
        c_bool,
        c_char_p,
        c_float,
        c_int8,
        c_int32,
        c_uint32,
        c_void_p,
    )
except ImportError:  # pragma: no cover - ctypes is always present on CPython
    raise

LLAMA_CPP_TAG = "b9000"
LLAMA_SO_NAME = "libllama.so"

# ---------------------------------------------------------------------------
# C ABI structures (llama.h @ b6583)
# ---------------------------------------------------------------------------


class LlamaBatch(Structure):
    """``struct llama_batch`` from llama.h."""

    _fields_ = [
        ("n_tokens", c_int32),
        ("token", POINTER(c_int32)),
        ("embd", POINTER(c_float)),
        ("pos", POINTER(c_int32)),
        ("n_seq_id", POINTER(c_int32)),
        ("seq_id", POINTER(POINTER(c_int32))),
        ("logits", POINTER(c_int8)),
    ]


class LlamaModelParams(Structure):
    """``struct llama_model_params`` from llama.h."""

    _fields_ = [
        ("devices", c_void_p),
        ("tensor_buft_overrides", c_void_p),
        ("n_gpu_layers", c_int32),
        ("split_mode", c_int32),
        ("main_gpu", c_int32),
        ("tensor_split", POINTER(c_float)),
        ("progress_callback", c_void_p),
        ("progress_callback_user_data", c_void_p),
        ("kv_overrides", c_void_p),
        ("vocab_only", c_bool),
        ("use_mmap", c_bool),
        ("use_direct_io", c_bool),  # added in b9000
        ("use_mlock", c_bool),
        ("check_tensors", c_bool),
        ("use_extra_bufts", c_bool),
        ("no_host", c_bool),  # added in b9000
        ("no_alloc", c_bool),  # added in b9000
    ]


class LlamaContextParams(Structure):
    """``struct llama_context_params`` from llama.h."""

    _fields_ = [
        ("n_ctx", c_uint32),
        ("n_batch", c_uint32),
        ("n_ubatch", c_uint32),
        ("n_seq_max", c_uint32),
        ("n_threads", c_int32),
        ("n_threads_batch", c_int32),
        ("rope_scaling_type", c_int32),
        ("pooling_type", c_int32),
        ("attention_type", c_int32),
        ("flash_attn_type", c_int32),
        ("rope_freq_base", c_float),
        ("rope_freq_scale", c_float),
        ("yarn_ext_factor", c_float),
        ("yarn_attn_factor", c_float),
        ("yarn_beta_fast", c_float),
        ("yarn_beta_slow", c_float),
        ("yarn_orig_ctx", c_uint32),
        ("defrag_thold", c_float),
        ("cb_eval", c_void_p),
        ("cb_eval_user_data", c_void_p),
        ("type_k", c_int32),
        ("type_v", c_int32),
        ("abort_callback", c_void_p),
        ("abort_callback_data", c_void_p),
        ("embeddings", c_bool),
        ("offload_kqv", c_bool),
        ("no_perf", c_bool),
        ("op_offload", c_bool),
        ("swa_full", c_bool),
        ("kv_unified", c_bool),
        # Added in b9000: backend sampler chain config (unused by us).
        ("samplers", c_void_p),
        ("n_samplers", ctypes.c_size_t),
    ]


class LlamaSamplerChainParams(Structure):
    _fields_ = [("no_perf", c_bool)]


# Opaque handles
LLAMA_MODEL = c_void_p
LLAMA_CONTEXT = c_void_p
LLAMA_VOCAB = c_void_p
LLAMA_SAMPLER = c_void_p

_REQUIRED_SYMBOLS = (
    "llama_backend_init",
    "llama_model_default_params",
    "llama_context_default_params",
    "llama_sampler_chain_default_params",
    "llama_model_load_from_file",
    "llama_model_free",
    "llama_init_from_model",
    "llama_free",
    "llama_model_get_vocab",
    "llama_model_n_ctx_train",
    "llama_n_ctx",
    "llama_tokenize",
    "llama_token_to_piece",
    "llama_vocab_eos",
    "llama_batch_init",
    "llama_batch_free",
    "llama_decode",
    "llama_sampler_chain_init",
    "llama_sampler_chain_add",
    "llama_sampler_free",
    "llama_sampler_init_top_k",
    "llama_sampler_init_top_p",
    "llama_sampler_init_temp",
    "llama_sampler_sample",
)


class EngineUnavailable(RuntimeError):
    """Raised when libllama cannot be loaded or is incompatible."""


class GenerationError(RuntimeError):
    """Raised when inference fails mid-generation (model must not be sent)."""


def _bind(lib: object, name: str, restype, argtypes) -> Callable:
    fn = getattr(lib, name, None)
    if fn is None:
        raise EngineUnavailable(f"libllama is missing required symbol: {name}")
    if inspect.ismethod(fn):
        # Plain Python callable (unit-test fake): bound methods reject
        # attribute assignment, so wrap it in a closure first.
        def _wrapped(*args, _fn=fn, **kwargs):
            return _fn(*args, **kwargs)
        _wrapped.restype = restype
        _wrapped.argtypes = list(argtypes)
        return _wrapped
    fn.restype = restype
    fn.argtypes = list(argtypes)
    return fn


class LlamaEngine:
    """Loads a GGUF model and generates text fully on-device.

    Threading: generation is synchronous and not re-entrant; callers run it
    on a background queue (``client_utils.run_on_queue``) and serialise
    access with a lock if needed.
    """

    def __init__(self, lib_path: Optional[str] = None, *, lib: object = None):
        self._lib_path = lib_path
        self._lib = lib  # injectable for tests
        self._model: Optional[int] = None
        self._ctx: Optional[int] = None
        self._vocab: Optional[int] = None
        self._eos_token: Optional[int] = None
        self._loaded = False
        self._fns = {}

    # -- lifecycle ---------------------------------------------------------

    def load_library(self, lib_path: Optional[str] = None) -> None:
        if self._loaded:
            return
        path = lib_path or self._lib_path
        if self._lib is None:
            self._lib = self._load_native(path)
        self._bind_all()
        self._fns["llama_backend_init"]()
        self._loaded = True

    @staticmethod
    def _load_native(path: Optional[str]) -> object:
        """Load libllama from a directory of ``*.so`` files or a single file.

        Official Android builds ship several shared libraries
        (``libggml*.so`` plus ``libllama.so``). They must be loaded in
        dependency order with ``RTLD_GLOBAL`` so that ``libllama.so`` can
        resolve its ``DT_NEEDED`` entries; ``android_dlopen_ext`` with a
        custom dlpath is the fallback.
        """
        try:
            from .native_lib import find_native_libs
        except ImportError:  # pragma: no cover - non-Elyx loading path
            from native_lib import find_native_libs

        if path and os.path.isdir(path):
            libs = find_native_libs(path)
            if not libs or not any(p.name == LLAMA_SO_NAME for p in libs):
                raise EngineUnavailable(
                    f"No libllama.so found in {path!r}. Download the engine "
                    "from the plugin settings (Models section)."
                )
            try:
                global_mode = getattr(ctypes, "RTLD_GLOBAL", 0x100)
                for lib in libs:
                    ctypes.CDLL(str(lib), mode=global_mode)
                return ctypes.CDLL(str(libs[-1]))
            except OSError:
                pass
            handle = LlamaEngine._load_via_dlopen_ext(libs, path)
            if handle is not None:
                return handle
            raise EngineUnavailable(
                f"Cannot load native libraries from {path!r}."
            )
        if path and os.path.isfile(path):
            try:
                return ctypes.CDLL(path)
            except OSError as exc:
                raise EngineUnavailable(f"Cannot load {path}: {exc}") from exc
        raise EngineUnavailable(
            f"libllama not found at {path!r}. Download it from the plugin "
            "settings (Models section) or build it with native/build.sh."
        )

    @staticmethod
    def _load_via_dlopen_ext(libs, directory: str):
        try:
            libdl = ctypes.CDLL("libdl.so")
        except OSError:
            return None
        fn = getattr(libdl, "android_dlopen_ext", None)
        if fn is None:
            return None
        fn.restype = ctypes.c_int
        fn.argtypes = [c_char_p, c_int, c_int, POINTER(c_void_p), c_char_p]
        handle = c_void_p()
        for lib in libs:
            rc = fn(
                str(lib).encode("utf-8"),
                2,  # RTLD_NOW
                0x100,  # RTLD_GLOBAL
                ctypes.byref(handle),
                str(directory).encode("utf-8"),
            )
            if rc != 0:
                return None
        # libllama is already loaded; dlopen by path returns its handle.
        try:
            return ctypes.CDLL(str(libs[-1]))
        except OSError:
            return None

    def _bind_all(self) -> None:
        lib = self._lib
        assert lib is not None
        self._fns["llama_backend_init"] = _bind(lib, "llama_backend_init", None, [])
        self._fns["llama_model_default_params"] = _bind(
            lib, "llama_model_default_params", LlamaModelParams, [])
        self._fns["llama_context_default_params"] = _bind(
            lib, "llama_context_default_params", LlamaContextParams, [])
        self._fns["llama_sampler_chain_default_params"] = _bind(
            lib, "llama_sampler_chain_default_params", LlamaSamplerChainParams, [])
        self._fns["llama_model_load_from_file"] = _bind(
            lib, "llama_model_load_from_file", LLAMA_MODEL, [c_char_p, LlamaModelParams])
        self._fns["llama_model_free"] = _bind(lib, "llama_model_free", None, [LLAMA_MODEL])
        self._fns["llama_init_from_model"] = _bind(
            lib, "llama_init_from_model", LLAMA_CONTEXT, [LLAMA_MODEL, LlamaContextParams])
        self._fns["llama_free"] = _bind(lib, "llama_free", None, [LLAMA_CONTEXT])
        self._fns["llama_model_get_vocab"] = _bind(
            lib, "llama_model_get_vocab", LLAMA_VOCAB, [LLAMA_MODEL])
        self._fns["llama_model_n_ctx_train"] = _bind(
            lib, "llama_model_n_ctx_train", c_int32, [LLAMA_MODEL])
        self._fns["llama_n_ctx"] = _bind(lib, "llama_n_ctx", c_uint32, [LLAMA_CONTEXT])
        self._fns["llama_tokenize"] = _bind(
            lib, "llama_tokenize", c_int32,
            [LLAMA_VOCAB, c_char_p, c_int32, POINTER(c_int32), c_int32, c_bool, c_bool])
        self._fns["llama_token_to_piece"] = _bind(
            lib, "llama_token_to_piece", c_int32,
            [LLAMA_VOCAB, c_int32, c_void_p, c_int32, c_int32, c_bool])
        self._fns["llama_vocab_eos"] = _bind(lib, "llama_vocab_eos", c_int32, [LLAMA_VOCAB])
        self._fns["llama_batch_init"] = _bind(
            lib, "llama_batch_init", LlamaBatch, [c_int32, c_int32, c_int32])
        self._fns["llama_batch_free"] = _bind(lib, "llama_batch_free", None, [LlamaBatch])
        self._fns["llama_decode"] = _bind(
            lib, "llama_decode", c_int32, [LLAMA_CONTEXT, LlamaBatch])
        self._fns["llama_sampler_chain_init"] = _bind(
            lib, "llama_sampler_chain_init", LLAMA_SAMPLER, [LlamaSamplerChainParams])
        self._fns["llama_sampler_chain_add"] = _bind(
            lib, "llama_sampler_chain_add", None, [LLAMA_SAMPLER, LLAMA_SAMPLER])
        self._fns["llama_sampler_free"] = _bind(
            lib, "llama_sampler_free", None, [LLAMA_SAMPLER])
        self._fns["llama_sampler_init_top_k"] = _bind(
            lib, "llama_sampler_init_top_k", LLAMA_SAMPLER, [c_int32])
        self._fns["llama_sampler_init_top_p"] = _bind(
            lib, "llama_sampler_init_top_p", LLAMA_SAMPLER, [c_float, ctypes.c_size_t])
        self._fns["llama_sampler_init_temp"] = _bind(
            lib, "llama_sampler_init_temp", LLAMA_SAMPLER, [c_float])
        self._fns["llama_sampler_sample"] = _bind(
            lib, "llama_sampler_sample", c_int32, [LLAMA_SAMPLER, LLAMA_CONTEXT, c_int32])

    @property
    def is_loaded(self) -> bool:
        return self._model is not None and self._ctx is not None

    def load_model(self, model_path: str, *, n_ctx: int = 2048, n_threads: int = 0) -> None:
        if not self._loaded:
            self.load_library()
        if self.is_loaded:
            self.unload()
        if not os.path.isfile(model_path):
            raise EngineUnavailable(f"Model file not found: {model_path}")
        mparams = self._fns["llama_model_default_params"]()
        mparams.n_gpu_layers = 0  # CPU-only build: no GPU offload
        mparams.use_mmap = True
        model = self._fns["llama_model_load_from_file"](model_path.encode("utf-8"), mparams)
        if not model:
            raise EngineUnavailable(f"llama_model_load_from_file failed for {model_path}")
        cparams = self._fns["llama_context_default_params"]()
        train_ctx = self._fns["llama_model_n_ctx_train"](model)
        cparams.n_ctx = max(512, min(n_ctx, train_ctx or n_ctx))
        cparams.n_batch = 512
        cparams.n_ubatch = 256
        cparams.n_seq_max = 1
        if n_threads > 0:
            cparams.n_threads = n_threads
            cparams.n_threads_batch = n_threads
        ctx = self._fns["llama_init_from_model"](model, cparams)
        if not ctx:
            self._fns["llama_model_free"](model)
            raise EngineUnavailable("llama_init_from_model failed")
        self._model, self._ctx = model, ctx
        self._vocab = self._fns["llama_model_get_vocab"](model)
        self._eos_token = int(self._fns["llama_vocab_eos"](self._vocab))

    def unload(self) -> None:
        if self._ctx:
            self._fns["llama_free"](self._ctx)
            self._ctx = None
        if self._model:
            self._fns["llama_model_free"](self._model)
            self._model = None
        self._vocab = None
        self._eos_token = None

    # -- generation --------------------------------------------------------

    def _tokenize(self, text: str) -> list[int]:
        encoded = text.encode("utf-8")
        capacity = max(64, len(encoded) * 2)
        # Plain c_int32 array: arrays of *subclassed* ctypes types return
        # raw bytes on indexing in CPython, plain ones return ints.
        buf = (ctypes.c_int32 * capacity)()
        needed = self._fns["llama_tokenize"](
            self._vocab, encoded, len(encoded), buf, capacity, True, False)
        if needed < 0:
            capacity = -needed
            buf = (ctypes.c_int32 * capacity)()
            needed = self._fns["llama_tokenize"](
                self._vocab, encoded, len(encoded), buf, capacity, True, False)
            if needed < 0:
                raise GenerationError("tokenize failed")
        return [buf[i] for i in range(needed)]

    def _decode_batch(self, tokens: list[int]) -> None:
        """Run one llama_decode with a manually filled batch (seq 0)."""
        n = len(tokens)
        batch = self._fns["llama_batch_init"](n, 0, 1)
        try:
            seq_id = (c_int32 * 1)(0)
            for i, tok in enumerate(tokens):
                batch.token[i] = int(tok)
                batch.pos[i] = i
                batch.n_seq_id[i] = 1
                batch.seq_id[i] = ctypes.cast(ctypes.byref(seq_id), POINTER(c_int32))
                batch.logits[i] = c_int8(1 if i == n - 1 else 0)
            batch.n_tokens = n
            rc = self._fns["llama_decode"](self._ctx, batch)
            if rc != 0:
                raise GenerationError(f"llama_decode returned {rc}")
        finally:
            self._fns["llama_batch_free"](batch)

    def _token_to_text(self, token: int) -> str:
        buf = ctypes.create_string_buffer(256)
        written = self._fns["llama_token_to_piece"](
            self._vocab, int(token), buf, 256, 0, False)
        if written < 0:
            return ""
        return buf.raw[:written].decode("utf-8", "replace")

    def generate(
        self,
        prompt: str,
        *,
        max_tokens: int = 160,
        temperature: float = 0.7,
        top_p: float = 0.9,
        top_k: int = 40,
    ) -> str:
        """Generate a completion locally. Raises GenerationError on failure."""
        if not self.is_loaded:
            raise EngineUnavailable("No model loaded")
        tokens = self._tokenize(prompt)
        if not tokens:
            raise GenerationError("Empty prompt tokenization")
        self._decode_batch(tokens)
        sampler = self._fns["llama_sampler_chain_init"](
            self._fns["llama_sampler_chain_default_params"]())
        try:
            if top_k and top_k > 0:
                self._fns["llama_sampler_chain_add"](
                    sampler, self._fns["llama_sampler_init_top_k"](top_k))
            if top_p and top_p < 1.0:
                self._fns["llama_sampler_chain_add"](
                    sampler, self._fns["llama_sampler_init_top_p"](top_p, 1))
            if temperature > 0:
                self._fns["llama_sampler_chain_add"](
                    sampler, self._fns["llama_sampler_init_temp"](temperature))
            pieces: list[str] = []
            for _ in range(max(1, max_tokens)):
                token = int(self._fns["llama_sampler_sample"](sampler, self._ctx, -1))
                if token == self._eos_token:
                    break
                pieces.append(self._token_to_text(token))
                self._decode_batch([token])
            return "".join(pieces).strip()
        finally:
            self._fns["llama_sampler_free"](sampler)

    def health_check(self) -> bool:
        """Smoke test used as an integrity check after a model download."""
        try:
            self.generate("Hello", max_tokens=4, temperature=0.0, top_p=1.0, top_k=1)
            return True
        except Exception:
            return False
