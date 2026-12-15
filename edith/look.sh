#!/bin/sh
# 더미가 부른 사람을 쳐다보게 한다. 처음 한 번은 프로그램을 만드느라 조금 걸린다(Xcode 명령줄 도구 필요)
cd "$(dirname "$0")" || exit 1
BIN="${TMPDIR:-/tmp}/edith-look"
[ "$BIN" -nt look.swift ] || swiftc -O look.swift -o "$BIN" || exit 1
exec "$BIN" "$@"
