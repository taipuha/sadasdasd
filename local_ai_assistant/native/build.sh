#!/usr/bin/env bash
# Build libllama.so for Android from llama.cpp b6583 (pinned).
#
# Prerequisites: Android NDK r26+ (cmake + ninja) and git.
# Usage:
#   export ANDROID_NDK_HOME=/path/to/ndk
#   ./build.sh
#
# Output: plugin/res/libllama-<abi>.so  (arm64-v8a, armeabi-v7a)
set -euo pipefail

LLAMA_TAG="b6583"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${ROOT}/.build/llama.cpp"
OUT="${ROOT}/plugin/res"

if [[ -z "${ANDROID_NDK_HOME:-}" && -z "${ANDROID_NDK_ROOT:-}" ]]; then
  echo "Set ANDROID_NDK_HOME to your Android NDK installation." >&2
  exit 1
fi
export ANDROID_NDK_HOME="${ANDROID_NDK_HOME:-$ANDROID_NDK_ROOT}"

if [[ ! -d "$WORK/.git" ]]; then
  git clone --depth 1 --branch "$LLAMA_TAG" https://github.com/ggml-org/llama.cpp "$WORK"
fi
mkdir -p "$OUT"

for ABI in arm64-v8a armeabi-v7a; do
  BUILD_DIR="${WORK}/build-${ABI}"
  cmake -S "$WORK" -B "$BUILD_DIR" \
    -DCMAKE_TOOLCHAIN_FILE="$ANDROID_NDK_HOME/build/cmake/android.toolchain.cmake" \
    -DANDROID_ABI="$ABI" \
    -DANDROID_PLATFORM=24 \
    -DCMAKE_BUILD_TYPE=Release \
    -DBUILD_SHARED_LIBS=ON \
    -DGGML_NATIVE=OFF \
    -DGGML_CUDA=OFF \
    -DGGML_VULKAN=OFF \
    -DGGML_METAL=OFF \
    -DLLAMA_CURL=OFF \
    -DLLAMA_TESTS=OFF \
    -DLLAMA_TOOLS=OFF
  cmake --build "$BUILD_DIR" --target llama -j"$(nproc)"
  cp -v "$BUILD_DIR/common/libllama.so" "$OUT/libllama-${ABI}.so" 2>/dev/null \
    || cp -v "$BUILD_DIR/libllama.so" "$OUT/libllama-${ABI}.so" \
    || find "$BUILD_DIR" -name 'libllama.so' -exec cp -v {} "$OUT/libllama-${ABI}.so" \;
done

echo "Built:"
ls -lh "$OUT"/libllama-*.so
echo "Next: package the plugin directory into local_ai_assistant.elyx (zip with refmap.yml at root)."
