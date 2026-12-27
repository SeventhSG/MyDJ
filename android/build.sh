#!/usr/bin/env bash
# Builds MyDJ Phone (the Android app) without Gradle: aapt2, javac, d8, zipalign, apksigner.
# Needs JDK 17+ (JAVA_HOME or ~/tools/jdk-17*) and the Android SDK (platform 35, build-tools 35).
# Signing: a release keystore outside the repo (MYDJ_KEYSTORE, default %LOCALAPPDATA%/MyDJ-dev).
set -euo pipefail
cd "$(dirname "$0")"
SDK="${ANDROID_HOME:-$LOCALAPPDATA/Android/Sdk}"
BT="$SDK/build-tools/35.0.0"
JAR="$SDK/platforms/android-35/android.jar"
JAVA_HOME="${JAVA_HOME:-$(ls -d "$HOME"/tools/jdk-17* | head -1)}"
export JAVA_HOME PATH="$JAVA_HOME/bin:$PATH"
KEYDIR="${MYDJ_KEYSTORE:-$LOCALAPPDATA/MyDJ-dev}"
OUT=$(mktemp -d)
mkdir -p build "$OUT/res" "$OUT/gen" "$OUT/classes" "$OUT/dex" "$OUT/pack/assets"

# The interface ships inside the app: the same UI the PC app shows (app/, npm run build).
[ -f ../app/build/index.html ] || (cd ../app && npm run build)
cp -r ../app/build "$OUT/pack/assets/www"
VERSION=$(sed -n 's/.*android:versionName="\([^"]*\)".*/\1/p' AndroidManifest.xml)
mkdir -p "$OUT/gen/com/seventhsg/mydj/phone"
printf 'package com.seventhsg.mydj.phone;\nfinal class BuildConfigVersion { static final String NAME = "%s"; }\n' "$VERSION" \
  > "$OUT/gen/com/seventhsg/mydj/phone/BuildConfigVersion.java"

"$BT/aapt2.exe" compile --dir res -o "$OUT/res"
"$BT/aapt2.exe" link -I "$JAR" --manifest AndroidManifest.xml -o "$OUT/base.apk" \
  --java "$OUT/gen" "$OUT"/res/*.flat --auto-add-overlay
javac -nowarn --release 17 -classpath "$JAR" -d "$OUT/classes" \
  $(find src "$OUT/gen" -name '*.java') 2>&1 | grep -v "^Note:" || true
"$BT/d8.bat" --release --min-api 26 --lib "$JAR" --output "$OUT/dex" $(find "$OUT/classes" -name '*.class')
cp "$OUT/base.apk" "$OUT/unsigned.apk"
(cd "$OUT/dex" && "$JAVA_HOME/bin/jar" uf ../unsigned.apk classes.dex)
# The UI goes in with jar, which writes "/" in paths. aapt2 on Windows writes "\\" and
# Android then cannot find a single file.
(cd "$OUT/pack" && "$JAVA_HOME/bin/jar" uf ../unsigned.apk assets)
if unzip -l "$OUT/unsigned.apk" | grep -q 'assets/www\\'; then echo "bad asset paths" >&2; exit 1; fi
"$BT/zipalign.exe" -f -p 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"

mkdir -p "$KEYDIR"
if [ ! -f "$KEYDIR/mydj-phone.jks" ]; then
  # A new signing key, made once. Every later version must be signed with it, or phones refuse
  # the update: back up this folder. It never goes in the repo.
  head -c 24 /dev/urandom | base64 | tr -d '/+=' > "$KEYDIR/storepass.txt"
  keytool -genkeypair -keystore "$KEYDIR/mydj-phone.jks" -alias mydj -keyalg RSA -keysize 3072 \
    -validity 10000 -dname "CN=SeventhSG, O=MyDJ" \
    -storepass:file "$KEYDIR/storepass.txt" -keypass:file "$KEYDIR/storepass.txt" >/dev/null
fi
"$BT/apksigner.bat" sign --ks "$KEYDIR/mydj-phone.jks" --ks-key-alias mydj \
  --ks-pass "file:$KEYDIR/storepass.txt" --out "$OUT/MyDJ-Phone.apk" "$OUT/aligned.apk"
"$BT/apksigner.bat" verify "$OUT/MyDJ-Phone.apk"
cp "$OUT/MyDJ-Phone.apk" build/MyDJ-Phone.apk
ls -la build/MyDJ-Phone.apk
