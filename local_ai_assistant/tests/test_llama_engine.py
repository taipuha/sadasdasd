"""ctypes engine: struct layouts, missing-library behaviour, fake-lib flow."""

import ctypes
from ctypes import POINTER, c_bool, c_int32, c_int8, c_float, c_void_p

import pytest

import llama_engine
from llama_engine import (
    EngineUnavailable,
    LlamaBatch,
    LlamaContextParams,
    LlamaEngine,
    LlamaModelParams,
)


def test_batch_layout_64bit():
    if ctypes.sizeof(c_void_p) != 8:
        pytest.skip("32-bit layout differs")
    # int32 + 6 pointers, 8-byte aligned: 4 + pad4 + 48 = 56
    assert ctypes.sizeof(LlamaBatch) == 56
    assert [name for name, _ in LlamaBatch._fields_] == [
        "n_tokens", "token", "embd", "pos", "n_seq_id", "seq_id", "logits"]


def test_context_params_first_fields():
    assert LlamaContextParams.n_ctx.offset == 0
    assert LlamaContextParams.n_batch.offset == 4
    assert LlamaContextParams.n_ubatch.offset == 8
    assert LlamaContextParams.n_seq_max.offset == 12
    assert LlamaContextParams.n_threads.offset == 16


def test_model_params_first_fields():
    assert [name for name, _ in LlamaModelParams._fields_][:3] == [
        "devices", "tensor_buft_overrides", "n_gpu_layers"]
    # b9000 added use_direct_io, no_host, no_alloc to the bool tail.
    assert LlamaModelParams._fields_[-8:] == [
        ("vocab_only", c_bool), ("use_mmap", c_bool), ("use_direct_io", c_bool),
        ("use_mlock", c_bool), ("check_tensors", c_bool),
        ("use_extra_bufts", c_bool), ("no_host", c_bool), ("no_alloc", c_bool)]


def test_context_params_tail():
    # b9000 appended samplers/n_samplers to llama_context_params.
    assert LlamaContextParams._fields_[-2:] == [
        ("samplers", c_void_p), ("n_samplers", ctypes.c_size_t)]


def test_missing_library_raises():
    engine = LlamaEngine(lib_path="/does/not/exist/libllama.so")
    with pytest.raises(EngineUnavailable):
        engine.load_library()


def test_generate_without_model_raises():
    engine = LlamaEngine(lib_path="/does/not/exist.so")
    with pytest.raises(EngineUnavailable):
        engine.generate("hello")


# ---------------------------------------------------------------------------
# Fake libllama implementing the subset used by LlamaEngine
# ---------------------------------------------------------------------------


class FakeLib:
    def __init__(self):
        self._sample_calls = 0

    def llama_backend_init(self):
        pass

    def llama_model_default_params(self):
        return llama_engine.LlamaModelParams()

    def llama_context_default_params(self):
        return llama_engine.LlamaContextParams()

    def llama_sampler_chain_default_params(self):
        return llama_engine.LlamaSamplerChainParams()

    def llama_model_load_from_file(self, path, params):
        assert params.n_gpu_layers == 0
        return 1

    def llama_model_free(self, model):
        pass

    def llama_init_from_model(self, model, params):
        assert params.n_ctx >= 512
        return 2

    def llama_free(self, ctx):
        pass

    def llama_model_get_vocab(self, model):
        return 3

    def llama_model_n_ctx_train(self, model):
        return 4096

    def llama_n_ctx(self, ctx):
        return 2048

    def llama_tokenize(self, vocab, text, text_len, buf, max_tokens, add, parse):
        for i, tok in enumerate((1, 2, 3)):
            buf[i] = tok
        return 3

    def llama_token_to_piece(self, vocab, token, buf, length, lstrip, special):
        pieces = {10: b"Hello", 11: b" world"}
        piece = pieces.get(getattr(token, "value", token), b"")
        ctypes.memmove(buf, piece, len(piece))
        return len(piece)

    def llama_vocab_eos(self, vocab):
        return 99

    def llama_batch_init(self, n, embd, n_seq_max):
        batch = llama_engine.LlamaBatch()
        batch.token = ctypes.cast((c_int32 * n)(), POINTER(c_int32))
        batch.embd = ctypes.cast((c_float * n)(), POINTER(c_float))
        batch.pos = ctypes.cast((c_int32 * n)(), POINTER(c_int32))
        batch.n_seq_id = ctypes.cast((c_int32 * n)(), POINTER(c_int32))
        batch.seq_id = ctypes.cast((POINTER(c_int32) * n)(), POINTER(POINTER(c_int32)))
        batch.logits = ctypes.cast((c_int8 * n)(), POINTER(c_int8))
        return batch

    def llama_batch_free(self, batch):
        pass

    def llama_decode(self, ctx, batch):
        assert batch.n_tokens > 0
        return 0

    def llama_sampler_chain_init(self, params):
        return 4

    def llama_sampler_chain_add(self, chain, sampler):
        pass

    def llama_sampler_free(self, sampler):
        pass

    def llama_sampler_init_top_k(self, k):
        return 5

    def llama_sampler_init_top_p(self, p, min_keep):
        return 6

    def llama_sampler_init_temp(self, t):
        return 7

    def llama_sampler_sample(self, sampler, ctx, idx):
        sequence = (10, 11, 99)  # "Hello", " world", EOS
        token = sequence[self._sample_calls % len(sequence)]
        self._sample_calls += 1
        return token


def test_full_generate_flow_with_fake_lib(tmp_path):
    model_file = tmp_path / "model.gguf"
    model_file.write_bytes(b"fake")
    engine = LlamaEngine(lib=FakeLib())
    engine.load_model(str(model_file), n_ctx=1024)
    assert engine.is_loaded
    text = engine.generate("Привет", max_tokens=10)
    assert text == "Hello world"
    engine.unload()
    assert not engine.is_loaded


def test_health_check_with_fake_lib(tmp_path):
    model_file = tmp_path / "model.gguf"
    model_file.write_bytes(b"fake")
    engine = LlamaEngine(lib=FakeLib())
    engine.load_model(str(model_file))
    assert engine.health_check() is True
