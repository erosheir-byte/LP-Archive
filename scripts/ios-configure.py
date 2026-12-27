#!/usr/bin/env python3
"""npx cap add ios 로 만든 ios/App 프로젝트를 출시용으로 설정한다 (release-ios.yml 에서 실행).

사용: python3 scripts/ios-configure.py <versionName> <buildNumber>
"""
import plistlib
import re
import sys
from pathlib import Path

APP_NAME = "Turnit"
BUNDLE_ID = "app.lparchive.vinyl"
TEAM_ID = "3268686MK5"
ADMOB_APP_ID = "ca-app-pub-5071878284765662~3491788213"
GOOGLE_REVERSED_CLIENT_ID = "com.googleusercontent.apps.1032038131088-j2jdccvaj2fn14r1su5uvhc4pqmi483d"

version, build = sys.argv[1], sys.argv[2]
root = Path("ios/App")

# 1) Info.plist
info_path = root / "App" / "Info.plist"
info = plistlib.loads(info_path.read_bytes())
info.update({
    "CFBundleDisplayName": APP_NAME,
    "CFBundleDevelopmentRegion": "ko",
    "UIRequiredDeviceCapabilities": ["arm64"],
    "UISupportedInterfaceOrientations": ["UIInterfaceOrientationPortrait"],
    "ITSAppUsesNonExemptEncryption": False,
    # Google 로그인 콜백 (GoogleSignIn 은 이 스킴이 없으면 로그인 시 강제 종료됨)
    "CFBundleURLTypes": [{"CFBundleURLSchemes": [GOOGLE_REVERSED_CLIENT_ID]}],
    # AdMob
    "GADApplicationIdentifier": ADMOB_APP_ID,
    "SKAdNetworkItems": [{"SKAdNetworkIdentifier": "cstr6suwn9.skadnetwork"}],
    # 권한 안내 문구
    "NSUserTrackingUsageDescription": "맞춤 광고를 보여 드리기 위해 사용합니다. 허용하지 않아도 앱은 그대로 쓸 수 있어요.",
    "NSCameraUsageDescription": "바코드를 스캔하거나 커버·디스크 사진을 찍어 바이닐을 등록할 때 카메라를 사용합니다.",
    "NSPhotoLibraryUsageDescription": "앨범에서 커버·디스크·주문내역 사진을 골라 등록할 때 사용합니다.",
    "NSPhotoLibraryAddUsageDescription": "컬렉션 카드와 턴테이블 영상을 사진 앨범에 저장할 때 사용합니다.",
})
info_path.write_bytes(plistlib.dumps(info))

# 2) Apple 로그인 권한 (entitlements)
ent_path = root / "App" / "App.entitlements"
ent_path.write_bytes(plistlib.dumps({"com.apple.developer.applesignin": ["Default"]}))

# 3) 빌드 설정: 번들 ID·팀·버전·아이폰 전용·entitlements (App 타깃의 Debug/Release 두 곳)
pbx_path = root / "App.xcodeproj" / "project.pbxproj"
pbx = pbx_path.read_text()
subs = [
    (r"PRODUCT_BUNDLE_IDENTIFIER = [^;]+;", f"PRODUCT_BUNDLE_IDENTIFIER = {BUNDLE_ID};"),
    (r"MARKETING_VERSION = [^;]+;", f"MARKETING_VERSION = {version};"),
    (r"CURRENT_PROJECT_VERSION = [^;]+;", f"CURRENT_PROJECT_VERSION = {build};"),
    (r'TARGETED_DEVICE_FAMILY = "1,2";', "TARGETED_DEVICE_FAMILY = 1;"),
    # 수동 서명: 자동 서명은 아카이브를 개발용으로 서명해 등록된 테스트 기기가 필요하다.
    # 인증서·프로파일은 scripts/ios-signing.py 가 빌드마다 API 로 만들고, 프로파일 이름은 환경변수로 받는다.
    (r"CODE_SIGN_STYLE = Automatic;", "CODE_SIGN_STYLE = Manual;\n\t\t\t\tPROVISIONING_PROFILE_SPECIFIER = \"$(IOS_PROFILE_NAME)\";"),
]
for pat, rep in subs:
    pbx, n = re.subn(pat, rep, pbx)
    if n == 0:
        sys.exit(f"pbxproj: '{pat}' 를 찾지 못함")
anchor = "INFOPLIST_FILE = App/Info.plist;"
if pbx.count(anchor) != 2:
    sys.exit(f"pbxproj: '{anchor}' 가 2곳이 아님 ({pbx.count(anchor)})")
pbx = pbx.replace(anchor, "CODE_SIGN_ENTITLEMENTS = App/App.entitlements;\n\t\t\t\t"
                  "CODE_SIGN_IDENTITY = \"Apple Distribution\";\n\t\t\t\t"
                  f"DEVELOPMENT_TEAM = {TEAM_ID};\n\t\t\t\t" + anchor)
pbx_path.write_text(pbx)

# 4) Podfile: 광고 플러그인(admob 6.x)은 UMP 2.x 이름으로 작성돼 있어 3.x 에서는 컴파일되지 않는다
pod_path = root / "Podfile"
pod = pod_path.read_text()
pod_anchor = "  # Add your Pods here\n"
if pod.count(pod_anchor) != 1:
    sys.exit("Podfile: 'Add your Pods here' 를 찾지 못함")
pod_path.write_text(pod.replace(pod_anchor, pod_anchor + "  pod 'GoogleUserMessagingPlatform', '2.7.0'\n"))
# cap add ios 가 이미 3.x 로 잠가 둔 버전을 버리고 다시 고르게 한다
(root / "Podfile.lock").unlink(missing_ok=True)

print(f"iOS 설정 완료: {APP_NAME} {version} ({build}), bundle {BUNDLE_ID}, team {TEAM_ID}")
