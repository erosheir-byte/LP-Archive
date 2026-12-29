#!/usr/bin/env python3
"""App Store Connect API 로 iOS 배포 서명을 준비/정리한다 (release-ios.yml 에서 실행, setup/cleanup 은 macOS 전용).

  python3 scripts/ios-signing.py check    # App Store Connect 에 번들 ID 가 맞는 앱이 있는지 확인 (리눅스에서도 가능)
  python3 scripts/ios-signing.py setup    # 인증서·App Store 프로파일 생성, 키체인에 설치, Apple 로그인 기능 켜기
  python3 scripts/ios-signing.py cleanup  # 이번 빌드에서 만든 인증서 해지·프로파일 삭제

필요 환경변수: ASC_KEY_ID, ASC_ISSUER_ID, ASC_KEY_PATH(.p8 경로), RUNNER_TEMP, GITHUB_ENV
외부 패키지 없이 openssl·security 명령과 표준 라이브러리만 쓴다.
"""
import base64
import json
import os
import plistlib
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.appstoreconnect.apple.com/v1"
BUNDLE_ID = "app.lparchive.vinyl"
TEAM_ID = "3268686MK5"
WORK = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "signing"
STATE = WORK / "state.json"
KEYCHAIN = str(WORK / "build.keychain-db")
KEYCHAIN_PW = "ci-build"


def run(*cmd, inp=None):
    return subprocess.run(cmd, input=inp, check=True, capture_output=True).stdout


def b64url(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def der_to_raw(sig):
    # openssl 의 ECDSA 서명(DER SEQUENCE{r,s})을 JWT(ES256)용 r||s 64바이트로
    assert sig[0] == 0x30
    i = 2 if sig[1] < 0x80 else 2 + (sig[1] & 0x7F)
    out = b""
    for _ in range(2):
        assert sig[i] == 0x02
        n = sig[i + 1]
        v = sig[i + 2:i + 2 + n].lstrip(b"\x00")
        out += v.rjust(32, b"\x00")
        i += 2 + n
    return out


def jwt():
    now = int(time.time())
    head = b64url(json.dumps({"alg": "ES256", "kid": os.environ["ASC_KEY_ID"], "typ": "JWT"}).encode())
    body = b64url(json.dumps({"iss": os.environ["ASC_ISSUER_ID"], "iat": now, "exp": now + 1100,
                              "aud": "appstoreconnect-v1"}).encode())
    sig = run("openssl", "dgst", "-sha256", "-sign", os.environ["ASC_KEY_PATH"], inp=f"{head}.{body}".encode())
    return f"{head}.{body}.{b64url(der_to_raw(sig))}"


def api(method, path, data=None):
    req = urllib.request.Request(API + path, method=method,
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Authorization": "Bearer " + jwt(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        sys.exit(f"App Store Connect API {method} {path} → HTTP {e.code}\n{detail}")


def check():
    # App Store Connect 에 이 번들 ID 의 앱이 있는지 먼저 확인 (없으면 업로드가 "Error Downloading App Information" 으로 실패)
    apps = [a["attributes"] for a in api("GET", "/apps?limit=200&fields[apps]=name,bundleId")["data"]]
    if not any(a["bundleId"] == BUNDLE_ID for a in apps):
        # 로그가 공개되므로 다른 앱 이름은 출력하지 않는다
        same = [f"'{a['name']}' → {a['bundleId']}" for a in apps if "turnit" in a["name"].lower()]
        sys.exit(f"::error::App Store Connect 에 번들 ID {BUNDLE_ID} 인 앱이 없음 "
                 f"(API 키로 보이는 앱 {len(apps)}개, Turnit: {', '.join(same) or '없음'})")
    print(f"App Store Connect 앱 확인: {BUNDLE_ID}")


def setup():
    WORK.mkdir(parents=True, exist_ok=True)
    state = {}

    # 1) 앱 ID 찾기 + Apple 로그인 기능 켜기 (프로파일에 entitlement 가 들어가야 함)
    found = api("GET", f"/bundleIds?filter[identifier]={BUNDLE_ID}&include=bundleIdCapabilities&limit=20")
    bundle = next((b for b in found.get("data", []) if b["attributes"]["identifier"] == BUNDLE_ID), None)
    if not bundle:
        sys.exit(f"앱 ID {BUNDLE_ID} 를 찾지 못함 (개발자 사이트 Identifiers 확인)")
    caps = [c["attributes"]["capabilityType"] for c in found.get("included", []) if c["type"] == "bundleIdCapabilities"]
    if "APPLE_ID_AUTH" not in caps:
        api("POST", "/bundleIdCapabilities", {"data": {"type": "bundleIdCapabilities", "attributes": {
            "capabilityType": "APPLE_ID_AUTH",
            "settings": [{"key": "APPLE_ID_AUTH_APP_CONSENT", "options": [{"key": "PRIMARY_APP_CONSENT"}]}]},
            "relationships": {"bundleId": {"data": {"type": "bundleIds", "id": bundle["id"]}}}}})
        print("앱 ID 에 Sign In with Apple 기능을 켬")

    # 2) 배포 인증서 (이번 빌드 전용, cleanup 에서 해지)
    key = WORK / "dist.key"
    run("openssl", "genrsa", "-out", str(key), "2048")
    csr = run("openssl", "req", "-new", "-key", str(key), "-subj", "/CN=Turnit CI/O=Turnit/C=KR").decode()
    cert = api("POST", "/certificates", {"data": {"type": "certificates", "attributes": {
        "certificateType": "DISTRIBUTION", "csrContent": csr}}})["data"]
    state["certId"] = cert["id"]
    STATE.write_text(json.dumps(state))
    der = base64.b64decode(cert["attributes"]["certificateContent"])
    (WORK / "dist.cer").write_bytes(der)
    run("openssl", "x509", "-inform", "DER", "-in", str(WORK / "dist.cer"), "-out", str(WORK / "dist.pem"))
    # macOS security 가 읽을 수 있도록 시스템 LibreSSL 로 p12 생성
    run("/usr/bin/openssl", "pkcs12", "-export", "-inkey", str(key), "-in", str(WORK / "dist.pem"),
        "-out", str(WORK / "dist.p12"), "-passout", "pass:" + KEYCHAIN_PW)

    # 3) 임시 키체인에 설치
    run("security", "create-keychain", "-p", KEYCHAIN_PW, KEYCHAIN)
    run("security", "set-keychain-settings", "-lut", "21600", KEYCHAIN)
    run("security", "unlock-keychain", "-p", KEYCHAIN_PW, KEYCHAIN)
    existing = [l.strip().strip('"') for l in run("security", "list-keychains", "-d", "user").decode().splitlines()]
    run("security", "list-keychains", "-d", "user", "-s", KEYCHAIN, *existing)
    wwdr = WORK / "AppleWWDRCAG3.cer"
    urllib.request.urlretrieve("https://www.apple.com/certificateauthority/AppleWWDRCAG3.cer", wwdr)
    subprocess.run(["security", "import", str(wwdr), "-k", KEYCHAIN], capture_output=True)
    run("security", "import", str(WORK / "dist.p12"), "-k", KEYCHAIN, "-P", KEYCHAIN_PW,
        "-T", "/usr/bin/codesign", "-T", "/usr/bin/security")
    run("security", "set-key-partition-list", "-S", "apple-tool:,apple:,codesign:", "-s", "-k", KEYCHAIN_PW, KEYCHAIN)

    # 4) App Store 배포 프로파일
    name = f"Turnit AppStore CI {int(time.time())}"
    prof = api("POST", "/profiles", {"data": {"type": "profiles", "attributes": {"name": name, "profileType": "IOS_APP_STORE"},
        "relationships": {"bundleId": {"data": {"type": "bundleIds", "id": bundle["id"]}},
                          "certificates": {"data": [{"type": "certificates", "id": cert["id"]}]}}}})["data"]
    state["profileId"] = prof["id"]
    STATE.write_text(json.dumps(state))
    content = base64.b64decode(prof["attributes"]["profileContent"])
    uuid = prof["attributes"]["uuid"]
    for d in ("~/Library/MobileDevice/Provisioning Profiles", "~/Library/Developer/Xcode/UserData/Provisioning Profiles"):
        p = Path(os.path.expanduser(d))
        p.mkdir(parents=True, exist_ok=True)
        (p / f"{uuid}.mobileprovision").write_bytes(content)

    # 5) 업로드 설정 (수동 서명 + 이번 프로파일)
    Path("ios/App/ExportOptions.plist").write_bytes(plistlib.dumps({
        "method": "app-store-connect",
        "destination": "export",
        "teamID": TEAM_ID,
        "signingStyle": "manual",
        "signingCertificate": "Apple Distribution",
        "provisioningProfiles": {BUNDLE_ID: name},
        "uploadSymbols": True,
        "manageAppVersionAndBuildNumber": False,
    }))

    with open(os.environ["GITHUB_ENV"], "a") as f:
        f.write(f"IOS_PROFILE_NAME={name}\n")
    print(f"서명 준비 완료: 인증서 {cert['id']}, 프로파일 '{name}' ({uuid})")


def cleanup():
    if not STATE.exists():
        print("정리할 서명 자원 없음")
        return
    state = json.loads(STATE.read_text())
    for kind, key in (("profiles", "profileId"), ("certificates", "certId")):
        if state.get(key):
            try:
                api("DELETE", f"/{kind}/{state[key]}")
                print(f"{kind} {state[key]} 삭제")
            except SystemExit as e:
                print(f"경고: {kind} {state[key]} 삭제 실패: {e}")
    subprocess.run(["security", "delete-keychain", KEYCHAIN], capture_output=True)


if __name__ == "__main__":
    {"check": check, "setup": setup, "cleanup": cleanup}[sys.argv[1]]()
