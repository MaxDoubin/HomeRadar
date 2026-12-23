#!/usr/bin/env bash
# A Mac asks the family before Home Radar may talk to the devices at home. Without a sentence
# of ours that question gives no reason, and many families choose "Don't Allow". This reads the
# packed app the way the Mac does and fails when the sentence is missing in one of the languages.
#
#   bash scripts/check_mac_question.sh "desktop/dist/mac/HomeRadar.app"
set -euo pipefail

app="${1:?Say which .app to check}"
english=""
# es_419 is Latin American Spanish: Electron brings that folder along, so a Mac looks there first.
for file in Info.plist Resources/en.lproj/InfoPlist.strings \
  Resources/es.lproj/InfoPlist.strings Resources/es_419.lproj/InfoPlist.strings; do
  path="$app/Contents/$file"
  if [ ! -f "$path" ]; then
    echo "Missing from the app: Contents/$file" >&2
    exit 1
  fi
  sentence="$(plutil -extract NSLocalNetworkUsageDescription raw -o - "$path")" || sentence=""
  if [ -z "$sentence" ]; then
    echo "Contents/$file does not say why Home Radar needs the local network" >&2
    exit 1
  fi
  case "$file" in
    Info.plist) english="$sentence" ;;
    */es*) if [ "$sentence" = "$english" ]; then echo "Contents/$file is not in Spanish" >&2; exit 1; fi ;;
  esac
  echo "$file: $sentence"
done
