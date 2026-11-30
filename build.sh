#!/bin/sh
# 원본(각 스킬 폴더 + shared/)에서 배포물을 다시 만든다.
#  - plugins/<플러그인>/skills/          플러그인 안의 스킬
#  - dist/<스킬>.zip                     claude.ai 스킬 업로드용 (폴더가 zip 맨 위)
#  - dist/<플러그인>-plugin.zip          claude.ai 플러그인 업로드용
set -e
cd "$(dirname "$0")"
./sync-shared.sh
rm -rf dist && mkdir -p dist

build_plugin() {
  P="plugins/$1"; shift
  rm -rf "$P/skills" && mkdir -p "$P/skills"
  for s in "$@"; do
    cp -R "$s" "$P/skills/"
    (zip -qr "dist/$s.zip" "$s" -x '*.DS_Store' -x '*__pycache__*')
  done
  (cd plugins && zip -qr "../dist/$(basename "$P")-plugin.zip" "$(basename "$P")" -x '*.DS_Store' -x '*__pycache__*')
  claude plugin validate "$P" >/dev/null
}

build_plugin influencer-marketing brand-setup influencer-vet influencer-discover influencer-outreach press-release-draft
build_plugin ad-budget ad-budget-review
claude plugin validate . >/dev/null && echo "검증 통과"
ls -1 dist
