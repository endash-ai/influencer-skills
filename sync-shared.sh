#!/bin/sh
# shared/ 의 공용 문서와 스크립트를 인스타를 읽는 스킬들로 복사한다. shared/ 가 원본이다.
cd "$(dirname "$0")" || exit 1
for s in brand-setup influencer-vet influencer-discover influencer-outreach; do
  cp shared/browsing-rules.md shared/ledger.md "$s/references/"
  mkdir -p "$s/scripts" && cp shared/scripts/ledger.py "$s/scripts/"
done
