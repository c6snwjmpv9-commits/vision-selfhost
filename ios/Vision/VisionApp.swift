import SwiftUI
import WebKit
import Security

private let visionNavy = UIColor(red: 16/255, green: 23/255, blue: 37/255, alpha: 1)

@main
struct VisionApp: App {
    var body: some Scene {
        WindowGroup {
            VisionDashboard()
                .background(Color(uiColor: visionNavy).ignoresSafeArea())
                .preferredColorScheme(.dark)
        }
    }
}

private struct VisionDashboard: View {
    @State private var address = EntryLink.load()
    @State private var input = ""
    @State private var error = ""
    @State private var failed = false
    @State private var attempt = 0
    @State private var showTools = false

    var body: some View {
        if let address {
            ZStack {
                GeometryReader { frame in
                    DashboardBrowser(address: address, topInset: frame.safeAreaInsets.top,
                                     failed: $failed, showTools: $showTools)
                        .id(attempt)
                        .ignoresSafeArea(.container, edges: [.top, .bottom])
                    Rectangle()
                        .fill(.ultraThinMaterial)
                        .frame(height: frame.safeAreaInsets.top)
                        .offset(y: -frame.safeAreaInsets.top)
                        .allowsHitTesting(false)
                        .accessibilityHidden(true)
                }
                if failed {
                    ContentUnavailableView {
                        Label("Vision ist nicht erreichbar", systemImage: "wifi.exclamationmark")
                    } actions: {
                        Button("Erneut verbinden") { failed = false; attempt += 1 }
                        Button("Zugangslink ändern") { self.address = nil; failed = false }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(.background)
                }
            }
            .sheet(isPresented: $showTools) {
                AppleCalendarView().presentationDragIndicator(.visible)
            }
        } else {
            NavigationStack {
                Form {
                    Section("Dein privater Vision-Link") {
                        SecureField("https://…", text: $input)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .keyboardType(.URL)
                        Button("Vision öffnen") {
                            guard let url = EntryLink.validate(input) else {
                                error = "Füge den vollständigen privaten Vision-Link mit /v/ ein."
                                return
                            }
                            guard EntryLink.save(url) else {
                                error = "Der Link konnte im Schlüsselbund nicht gespeichert werden."
                                return
                            }
                            address = url
                            input = ""
                            error = ""
                        }
                        if !error.isEmpty { Text(error) }
                    }
                }
                .navigationTitle("Vision verbinden")
            }
        }
    }
}

private enum EntryLink {
    static let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "com.jahnlabs.vision.entry",
        kSecAttrAccount as String: "dashboard"
    ]

    static let allowedHosts = Bundle.main.object(forInfoDictionaryKey: "VisionAllowedHosts") as? [String] ?? []

    static func validate(_ text: String) -> URL? {
        guard let parts = URLComponents(string: text.trimmingCharacters(in: .whitespacesAndNewlines)),
              parts.scheme == "https", let host = parts.host, !host.isEmpty,
              allowedHosts.isEmpty || allowedHosts.contains(host.lowercased()),
              parts.user == nil, parts.password == nil, parts.port == nil,
              parts.query == nil, parts.fragment == nil,
              parts.percentEncodedPath.range(of: #"^/v/[A-Za-z0-9_-]{43,128}$"#, options: .regularExpression) != nil
        else { return nil }
        return parts.url
    }

    static func load() -> URL? {
        // Xcode can provision the private link in the app's temporary container.
        let setupFile = FileManager.default.temporaryDirectory.appendingPathComponent("vision-entry.txt")
        if let text = try? String(contentsOf: setupFile, encoding: .utf8),
           let url = validate(text), save(url) {
            try? FileManager.default.removeItem(at: setupFile)
            return url
        }
        var lookup = query
        lookup[kSecReturnData as String] = true
        var value: CFTypeRef?
        guard SecItemCopyMatching(lookup as CFDictionary, &value) == errSecSuccess,
              let data = value as? Data, let text = String(data: data, encoding: .utf8) else { return nil }
        return validate(text)
    }

    static func save(_ url: URL) -> Bool {
        let attributes: [String: Any] = [
            kSecValueData as String: Data(url.absoluteString.utf8),
            kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        ]
        let result = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if result == errSecItemNotFound {
            return SecItemAdd(query.merging(attributes) { _, new in new } as CFDictionary, nil) == errSecSuccess
        }
        return result == errSecSuccess
    }
}

private struct DashboardBrowser: UIViewRepresentable {
    let address: URL
    let topInset: CGFloat
    @Binding var failed: Bool

    @Binding var showTools: Bool
    func makeCoordinator() -> Coordinator { Coordinator(failed: $failed, showTools: $showTools, host: address.host) }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.userContentController.addUserScript(WKUserScript(
            source: Self.insetScript(topInset), injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        config.applicationNameForUserAgent = "VisionNative/2"
        let view = WKWebView(frame: .zero, configuration: config)
        view.scrollView.contentInsetAdjustmentBehavior = .never
        view.isOpaque = false
        view.backgroundColor = visionNavy
        view.scrollView.backgroundColor = visionNavy
        view.underPageBackgroundColor = visionNavy
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.allowsBackForwardNavigationGestures = true
        view.load(URLRequest(url: address))
        return view
    }

    private static func insetScript(_ inset: CGFloat) -> String {
        "document.documentElement.style.setProperty('--vision-status-height', '\(inset)px')"
    }

    func updateUIView(_ view: WKWebView, context: Context) {
        context.coordinator.topInset = topInset
        if !view.isLoading { view.evaluateJavaScript(Self.insetScript(topInset)) }
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        @Binding var failed: Bool
        @Binding var showTools: Bool
        let host: String?
        var topInset: CGFloat = 0

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            webView.evaluateJavaScript(DashboardBrowser.insetScript(topInset))
        }
        init(failed: Binding<Bool>, showTools: Binding<Bool>, host: String?) {
            _failed = failed
            _showTools = showTools
            self.host = host
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            if action.request.url?.scheme == "vision-tools" {
                if action.request.url?.host == "calendar", action.navigationType == .linkActivated,
                   action.sourceFrame.isMainFrame, action.sourceFrame.securityOrigin.protocol == "https",
                   action.sourceFrame.securityOrigin.host == host { showTools = true }
                decisionHandler(.cancel)
            } else {
                decisionHandler(.allow)
            }
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            if (error as NSError).code != NSURLErrorCancelled { failed = true }
        }

        func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            if navigationResponse.isForMainFrame, let response = navigationResponse.response as? HTTPURLResponse,
               response.statusCode >= 400 {
                failed = true
                decisionHandler(.cancel)
            } else {
                decisionHandler(.allow)
            }
        }

        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if navigationAction.targetFrame == nil, let url = navigationAction.request.url,
               url.scheme == "https" || url.scheme == "http" {
                UIApplication.shared.open(url)
            }
            return nil
        }
    }
}
