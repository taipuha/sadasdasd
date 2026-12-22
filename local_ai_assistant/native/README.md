# Native engine: libllama.so

The plugin's inference engine is `plugin/src/llama_engine.py` — a `ctypes`
binding to llama.cpp's C API, pinned to **llama.cpp `b6583`**. The ctypes
struct layouts were taken field-by-field from `include/llama.h` at that tag.

## Why a pre-built `.so`?

exteraGram's plugin PIP installs only pure-Python (`-none-any`) wheels, so
`llama-cpp-python` (a native extension) cannot be installed inside the app.
The only honest local-inference path is a pre-built `libllama.so` driven
through `ctypes` (Chaquopy ships ctypes).

## Build

```bash
export ANDROID_NDK_HOME=/path/to/android-ndk
./build.sh   # produces plugin/res/libllama-{arm64-v8a,armeabi-v7a}.so
```

Requirements: Android NDK r26+, CMake, Ninja, network access to GitHub.
The script clones `b6583` (shallow) and builds CPU-only (`-DGGML_NATIVE=OFF`,
no CUDA/Vulkan/Metal). Rebuild if you change the pinned tag — the ctypes
structs in `llama_engine.py` must be re-checked against the new header.

## Runtime resolution

`main.py` resolves the library in this order:

1. Custom path from plugin settings ("Путь к libllama.so").
2. Elyx assets (`assets["libllama-<abi>.so"]`).
3. Filesystem fallback: `plugin/res/libllama-<abi>.so` next to the code.

If the file is missing or any required symbol is absent, the engine raises
`EngineUnavailable` and the plugin falls back to drafts / no-op — it never
sends anything and never uses a remote service.
