package com.aquatwin.ai;

import android.os.Build;
import android.os.Bundle;
import android.view.Display;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import com.getcapacitor.BridgeActivity;
import java.lang.reflect.Method;

// AQUATWIN_NATIVE_SECURITY_V1 + 120HZ_FAST_RESPONSE
public class MainActivity extends BridgeActivity {
    // Disabled so screenshots and screen recording work normally in the app
    private static final boolean ENABLE_SCREEN_CAPTURE_LOCK = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        // 1. Unlock native 120Hz+ high refresh rate display mode & hardware acceleration
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED);
        requestHighRefreshRate();

        // 2. Allow screenshots, screen recording & Recent Apps previews
        if (ENABLE_SCREEN_CAPTURE_LOCK) {
            getWindow().setFlags(
                WindowManager.LayoutParams.FLAG_SECURE,
                WindowManager.LayoutParams.FLAG_SECURE
            );
        } else {
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);
        }

        // 3. Disable remote Chrome DevTools WebView debugging in production
        WebView.setWebContentsDebuggingEnabled(false);

        // 4. Optimize Capacitor WebView for 120Hz smooth touch & hardened security
        try {
            if (getBridge() != null && getBridge().getWebView() != null) {
                WebView wv = getBridge().getWebView();
                wv.setOverScrollMode(View.OVER_SCROLL_NEVER);
                wv.setHorizontalScrollBarEnabled(false);
                wv.setVerticalScrollBarEnabled(false);
                // Avoid allocating an extra full-screen FBO layer over hardware-accelerated WebView
                wv.setLayerType(View.LAYER_TYPE_NONE, null);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    wv.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false);
                }
                WebSettings ws = wv.getSettings();
                ws.setCacheMode(WebSettings.LOAD_DEFAULT);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                    ws.setOffscreenPreRaster(true);
                }
                ws.setAllowFileAccess(false);
                ws.setAllowContentAccess(false);
                ws.setAllowFileAccessFromFileURLs(false);
                ws.setAllowUniversalAccessFromFileURLs(false);
                ws.setGeolocationEnabled(false);
                ws.setSaveFormData(false);
                ws.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
                CookieManager.getInstance().setAcceptThirdPartyCookies(wv, false);
            }
        } catch (Exception ignored) {
        }
    }

    @Override
    public void onStart() {
        super.onStart();
        requestHighRefreshRate();
    }

    @Override
    public void onResume() {
        super.onResume();
        requestHighRefreshRate();
    }

    @Override
    public void onAttachedToWindow() {
        super.onAttachedToWindow();
        requestHighRefreshRate();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            requestHighRefreshRate();
        }
    }

    private void requestHighRefreshRate() {
        try {
            Window window = getWindow();
            if (window == null) return;

            Display display = null;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                display = getDisplay();
            }
            if (display == null) {
                display = getWindowManager().getDefaultDisplay();
            }
            if (display != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                Display.Mode current = display.getMode();
                Display.Mode best = current;
                for (Display.Mode m : display.getSupportedModes()) {
                    if (m.getPhysicalWidth() == current.getPhysicalWidth()
                        && m.getPhysicalHeight() == current.getPhysicalHeight()
                        && m.getRefreshRate() > best.getRefreshRate()) {
                        best = m;
                    }
                }
                WindowManager.LayoutParams lp = window.getAttributes();
                float targetHz = best.getRefreshRate();
                if (lp.preferredDisplayModeId != best.getModeId() || lp.preferredRefreshRate != targetHz) {
                    lp.preferredDisplayModeId = best.getModeId();
                    lp.preferredRefreshRate = targetHz;
                    window.setAttributes(lp);
                }
            }

            // Opt out of Android 15+ adaptive frame-rate power throttling so gestures stay locked at 120Hz
            if (Build.VERSION.SDK_INT >= 35) {
                try {
                    Method m = Window.class.getMethod("setFrameRatePowerSavingsBalanced", boolean.class);
                    m.invoke(window, false);
                } catch (Exception ignored) {
                }
            }
        } catch (Exception ignored) {
        }
    }
}
