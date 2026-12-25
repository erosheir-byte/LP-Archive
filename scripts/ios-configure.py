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
]
for pat, rep in subs:
    pbx, n = re.subn(pat, rep, pbx)
    if n == 0:
        sys.exit(f"pbxproj: '{pat}' 를 찾지 못함")
anchor = "INFOPLIST_FILE = App/Info.plist;"
if pbx.count(anchor) != 2:
    sys.exit(f"pbxproj: '{anchor}' 가 2곳이 아님 ({pbx.count(anchor)})")
# 배포용(Apple Distribution) 서명: 기본값인 개발용 서명은 등록된 테스트 기기가 있어야 프로파일을 만들 수 있어 실패한다
pbx = pbx.replace(anchor, "CODE_SIGN_ENTITLEMENTS = App/App.entitlements;\n\t\t\t\t"
                  "CODE_SIGN_IDENTITY = \"Apple Distribution\";\n\t\t\t\t"
                  f"DEVELOPMENT_TEAM = {TEAM_ID};\n\t\t\t\t" + anchor)
pbx_path.write_text(pbx)

# 4) 업로드 설정
(root / "ExportOptions.plist").write_bytes(plistlib.dumps({
    "method": "app-store-connect",
    "destination": "upload",
    "teamID": TEAM_ID,
    "signingStyle": "automatic",
    "uploadSymbols": True,
    "manageAppVersionAndBuildNumber": False,
}))

print(f"iOS 설정 완료: {APP_NAME} {version} ({build}), bundle {BUNDLE_ID}, team {TEAM_ID}")
