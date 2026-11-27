#!/bin/sh
# 원본(각 스킬 폴더 + shared/)에서 배포물을 다시 만든다.
#  - plugins/influencer-marketing/skills/   플러그인 안의 스킬
#  - dist/<스킬>.zip                        claude.ai 스킬 업로드용 (폴더가 zip 맨 위)
#  - dist/influencer-marketing-plugin.zip   claude.ai 플러그인 업로드용
set -e
cd "$(dirname "$0")"
./sync-shared.sh
SKILLS="brand-setup influencer-vet influencer-discover influencer-outreach press-release-draft"
P=plugins/influencer-marketing
rm -rf "$P/skills" dist && mkdir -p "$P/skills" dist
for s in $SKILLS; do
  cp -R "$s" "$P/skills/"
  (zip -qr "dist/$s.zip" "$s" -x '*.DS_Store' -x '*__pycache__*')
done
(cd plugins && zip -qr ../dist/influencer-marketing-plugin.zip influencer-marketing -x '*.DS_Store' -x '*__pycache__*')
claude plugin validate "$P" >/dev/null && claude plugin validate . >/dev/null && echo "검증 통과"
ls -1 dist
