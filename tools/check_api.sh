#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .cache/bedrock-types/src
npm install --prefix .cache/bedrock-types --no-save --no-package-lock --silent typescript@6.0.2 @minecraft/server@2.0.0 @minecraft/server-ui@2.0.0
cp packs/HollowMidnight_BP/scripts/*.js .cache/bedrock-types/src/
.cache/bedrock-types/node_modules/.bin/tsc --noEmit --allowJs --checkJs --skipLibCheck --target es2020 --module esnext --moduleResolution bundler --noImplicitAny false --strictNullChecks false .cache/bedrock-types/src/*.js
