#!/usr/bin/env bash
# Cross-compiles the dump DLL + injector for Windows with zig cc.
# Outputs: dist/ff_dump64.dll dist/ff_dump32.dll dist/inject64.exe dist/inject32.exe
set -euo pipefail
cd "$(dirname "$0")"

ZIG="${ZIG:-/home/user/toolchains/zig-x86_64-linux-0.17.1/zig}"
MH=vendor/minhook-1.3.3
SRCS=(ff_dump.c "$MH/src/buffer.c" "$MH/src/hook.c" "$MH/src/trampoline.c"
      "$MH/src/hde/hde32.c" "$MH/src/hde/hde64.c")

mkdir -p dist

echo "== ff_dump64.dll =="
"$ZIG" cc -target x86_64-windows-gnu -O2 -Wall -shared \
    -I "$MH/include" -o dist/ff_dump64.dll "${SRCS[@]}" -lws2_32

echo "== ff_dump32.dll =="
"$ZIG" cc -target x86-windows-gnu -O2 -Wall -shared \
    -I "$MH/include" -o dist/ff_dump32.dll "${SRCS[@]}" -lws2_32

echo "== inject64.exe =="
"$ZIG" cc -target x86_64-windows-gnu -O2 -Wall -o dist/inject64.exe inject.c

echo "== inject32.exe =="
"$ZIG" cc -target x86-windows-gnu -O2 -Wall -o dist/inject32.exe inject.c

echo "OK:"
ls -la dist/
