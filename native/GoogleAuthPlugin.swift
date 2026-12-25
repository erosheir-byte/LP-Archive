import Foundation
import Capacitor
import GoogleSignIn

// @codetrix-studio/capacitor-google-auth 의 iOS 구현을 GoogleSignIn 7 API 로 옮긴 것.
// 원본은 GoogleSignIn 6.2.4 에 묶여 있는데, 6.x 와 그 의존성은 Apple 이 요구하는 개인정보 매니페스트가 없어
// App Store 업로드가 거절된다(ITMS-91061). JS 쪽 API(initialize/signIn/refresh/signOut, 반환 형식)는 그대로.
@objc(GoogleAuth)
public class GoogleAuth: CAPPlugin {
    var signInCall: CAPPluginCall?
    var forceAuthCode: Bool = false
    var additionalScopes: [String] = []

    func loadSignInClient(customClientId: String, customScopes: [String]) {
        GIDSignIn.sharedInstance.configuration = GIDConfiguration(clientID: customClientId, serverClientID: getServerClientIdValue())
        let defaultGrantedScopes = ["email", "profile", "openid"]
        additionalScopes = customScopes.filter { !defaultGrantedScopes.contains($0) }
        NotificationCenter.default.removeObserver(self, name: Notification.Name(Notification.Name.capacitorOpenURL.rawValue), object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(handleOpenUrl(_:)), name: Notification.Name(Notification.Name.capacitorOpenURL.rawValue), object: nil)
    }

    public override func load() {}

    @objc
    func initialize(_ call: CAPPluginCall) {
        guard let clientId = call.getString("clientId") ?? getClientIdValue() else {
            NSLog("GoogleAuth: no client id found in config")
            call.resolve()
            return
        }
        let customScopes = call.getArray("scopes", String.self) ?? (getConfigValue("scopes") as? [String] ?? [])
        forceAuthCode = call.getBool("grantOfflineAccess") ?? (getConfigValue("forceCodeForRefreshToken") as? Bool ?? false)
        loadSignInClient(customClientId: clientId, customScopes: customScopes)
        call.resolve()
    }

    @objc
    func signIn(_ call: CAPPluginCall) {
        signInCall = call
        DispatchQueue.main.async {
            if GIDSignIn.sharedInstance.configuration == nil, let clientId = self.getClientIdValue() {
                self.loadSignInClient(customClientId: clientId, customScopes: [])
            }
            if GIDSignIn.sharedInstance.hasPreviousSignIn() && !self.forceAuthCode {
                GIDSignIn.sharedInstance.restorePreviousSignIn { user, error in
                    if let error = error {
                        self.signInCall?.reject(error.localizedDescription)
                        return
                    }
                    guard let user = user else {
                        self.signInCall?.reject("Something went wrong.")
                        return
                    }
                    self.resolveSignInCallWith(user: user, serverAuthCode: nil)
                }
            } else {
                guard let presentingVc = self.bridge?.viewController else {
                    self.signInCall?.reject("No view controller to present sign-in from.")
                    return
                }
                GIDSignIn.sharedInstance.signIn(withPresenting: presentingVc, hint: nil, additionalScopes: self.additionalScopes) { result, error in
                    if let error = error {
                        self.signInCall?.reject(error.localizedDescription, "\((error as NSError).code)")
                        return
                    }
                    guard let result = result else {
                        self.signInCall?.reject("Something went wrong.")
                        return
                    }
                    self.resolveSignInCallWith(user: result.user, serverAuthCode: result.serverAuthCode)
                }
            }
        }
    }

    @objc
    func refresh(_ call: CAPPluginCall) {
        DispatchQueue.main.async {
            guard let current = GIDSignIn.sharedInstance.currentUser else {
                call.reject("User not logged in.")
                return
            }
            current.refreshTokensIfNeeded { user, error in
                guard let user = user else {
                    call.reject(error?.localizedDescription ?? "Something went wrong.")
                    return
                }
                call.resolve([
                    "accessToken": user.accessToken.tokenString,
                    "idToken": user.idToken?.tokenString ?? NSNull(),
                    "refreshToken": user.refreshToken.tokenString
                ])
            }
        }
    }

    @objc
    func signOut(_ call: CAPPluginCall) {
        DispatchQueue.main.async {
            GIDSignIn.sharedInstance.signOut()
        }
        call.resolve()
    }

    @objc
    func handleOpenUrl(_ notification: Notification) {
        guard let object = notification.object as? [String: Any], let url = object["url"] as? URL else { return }
        _ = GIDSignIn.sharedInstance.handle(url)
    }

    func getClientIdValue() -> String? {
        if let clientId = getConfig().getString("iosClientId") { return clientId }
        if let clientId = getConfig().getString("clientId") { return clientId }
        if let path = Bundle.main.path(forResource: "GoogleService-Info", ofType: "plist"),
           let dict = NSDictionary(contentsOfFile: path) as? [String: AnyObject],
           let clientId = dict["CLIENT_ID"] as? String {
            return clientId
        }
        return nil
    }

    func getServerClientIdValue() -> String? {
        return getConfig().getString("serverClientId")
    }

    func resolveSignInCallWith(user: GIDGoogleUser, serverAuthCode: String?) {
        var userData: [String: Any] = [
            "authentication": [
                "accessToken": user.accessToken.tokenString,
                "idToken": user.idToken?.tokenString ?? NSNull(),
                "refreshToken": user.refreshToken.tokenString
            ],
            "serverAuthCode": serverAuthCode ?? NSNull(),
            "email": user.profile?.email ?? NSNull(),
            "familyName": user.profile?.familyName ?? NSNull(),
            "givenName": user.profile?.givenName ?? NSNull(),
            "id": user.userID ?? NSNull(),
            "name": user.profile?.name ?? NSNull()
        ]
        if let imageUrl = user.profile?.imageURL(withDimension: 100)?.absoluteString {
            userData["imageUrl"] = imageUrl
        }
        signInCall?.resolve(userData)
    }
}
