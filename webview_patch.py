"""Let Zenith's own page (served from 127.0.0.1) use the camera and microphone inside pywebview's WKWebView.
macOS still asks the user once per device through its own privacy prompt."""
import objc


def apply():
    from webview.platforms import cocoa

    def webView_requestMediaCapturePermissionForOrigin_initiatedByFrame_type_decisionHandler_(
            self, webview, origin, frame, media_type, handler):
        host = str(origin.host()) if origin is not None else ""
        handler(1 if host in ("127.0.0.1", "localhost") else 2)  # 1 = grant, 2 = deny

    m = objc.selector(
        webView_requestMediaCapturePermissionForOrigin_initiatedByFrame_type_decisionHandler_,
        selector=b"webView:requestMediaCapturePermissionForOrigin:initiatedByFrame:type:decisionHandler:",
        signature=b"v@:@@@q@?",
    )
    objc.classAddMethods(cocoa.BrowserView.BrowserDelegate, [m])
