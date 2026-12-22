Place the native inference library here before packaging the .elyx:

    libllama-arm64-v8a.so
    libllama-armeabi-v7a.so

Build them from llama.cpp b6583 with native/build.sh (Android NDK).
The plugin resolves the file matching the device ABI; a custom path can
also be set in the plugin settings ("Путь к libllama.so").

Do NOT commit prebuilt .so files to this repository unless you rebuild
and verify them — they must match llama.cpp b6583 exactly (see
plugin/src/llama_engine.py).
