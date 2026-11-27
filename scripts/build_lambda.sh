#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
BUILD_DIR="$BACKEND_DIR/.build"

echo "Building Python 3.12 ARM64 Lambda bundle in $BUILD_DIR..."
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR"

# Export runtime dependencies (excluding boto3/botocore provided by AWS Lambda runtime)
uv export \
  --directory "$BACKEND_DIR" \
  --no-dev \
  --no-hashes \
  --no-emit-project \
  | grep -v -E '^(boto3|botocore|s3transfer|jmespath)([=<>!~ ]|$)' \
  > "$BUILD_DIR/requirements.txt"

uv pip install \
  --target "$BUILD_DIR" \
  --python-platform aarch64-manylinux_2_28 \
  --python-version 3.12 \
  --only-binary :all: \
  -r "$BUILD_DIR/requirements.txt"

rm -f "$BUILD_DIR/requirements.txt"
cp -R "$BACKEND_DIR/app" "$BUILD_DIR/app"

echo "Lambda bundle ready: $(du -sh "$BUILD_DIR" | cut -f1)"
