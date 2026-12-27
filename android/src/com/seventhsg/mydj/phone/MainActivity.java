package com.seventhsg.mydj.phone;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.Presentation;
import android.content.Intent;
import android.hardware.display.DisplayManager;
import android.provider.Settings;
import android.view.Display;
import android.widget.Toast;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.widget.FrameLayout;

import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;
import java.util.Map;

/**
 * MyDJ Phone. The whole interface ships inside the app (assets/www, the same UI as the PC app),
 * so it opens at once and never depends on a website. mydj.seventhmc.com is only the server that
 * introduces this phone to the user's PC; after that the two talk directly, encrypted end to end.
 *
 * The UI is served from APP_HOST, a secure https origin that exists only inside this app (no
 * request for it ever leaves the phone). Links anywhere else open in the browser, so the bridge
 * below is never offered to another site.
 */
public class MainActivity extends Activity {
    static final String APP_HOST = "appassets.androidplatform.net";
    static final String HOME = "https://" + APP_HOST + "/";

    private WebView web;
    private FrameLayout root;
    private int topColor = Color.rgb(11, 12, 13), bottomColor = topColor;
    private volatile boolean ours = false;
    private Presentation presentation;
    private boolean visualsFull;
    private boolean returningFromCast;
    private static MainActivity live;
    /** Android's splash screen, kept up until the page has drawn its opening. Null once lifted. */
    private View splash;
    private boolean opened;

    /** A lock screen, headset or notification button: the page decides what it does. Main thread. */
    static void media(String action) { send("mydj-media", action); }

    /** From the saving notification: "cancel", or "open" to show the saved mixes. Main thread. */
    static void save(String action) { send("mydj-save", action); }

    /** Set on the intent of a saving notification. */
    static final String SAVED = "saved";
    private volatile boolean wantsSaved;
    private boolean onScreen;

    private static void send(String event, String action) {
        MainActivity a = live;
        if (a == null || !a.ours || a.isDestroyed()) return;
        a.web.evaluateJavascript("window.dispatchEvent(new CustomEvent('" + event + "',{detail:"
            + org.json.JSONObject.quote(action) + "}))", null);
    }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        live = this;
        wantsSaved = saved == null && getIntent().getBooleanExtra(SAVED, false);
        edgeToEdge();
        if (Build.VERSION.SDK_INT >= 31) {
            getSplashScreen().setOnExitAnimationListener(v -> {
                if (opened) { v.remove(); return; }
                splash = v;
                v.postDelayed(this::liftSplash, 5000); // a page that never starts must not hide behind it
            });
        }

        web = new WebView(this);
        web.setBackgroundColor(Color.rgb(11, 12, 13));
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false); // the music starts as soon as the PC connects
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setUserAgentString(s.getUserAgentString() + " MyDJPhone/" + BuildConfigVersion.NAME);

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                if (isApp(u)) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception ignored) { }
                return true;
            }

            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                return isApp(u) ? asset(u.getPath()) : null; // everything else: the network, as usual
            }

            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap icon) {
                ours = isApp(Uri.parse(url));
                stopDisplay();
                setVisualsFull(false);
            }
        });
        web.setWebChromeClient(new WebChromeClient());
        web.addJavascriptInterface(new Bridge(), "MyDJApp");

        if (Build.VERSION.SDK_INT >= 33) {
            requestPermissions(new String[] { "android.permission.POST_NOTIFICATIONS" }, 1);
        }
        // The page sits inside the safe area: never under the clock, a notch or camera hole (also
        // sideways), the gesture bar, or the keyboard. The strips around it take the theme colour.
        root = new FrameLayout(this);
        root.setBackground(new Strips());
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        root.setOnApplyWindowInsetsListener((v, in) -> {
            int l, t, r, b;
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets i = in.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                l = i.left; t = i.top; r = i.right; b = i.bottom;
            } else {
                l = in.getSystemWindowInsetLeft(); t = in.getSystemWindowInsetTop();
                r = in.getSystemWindowInsetRight(); b = in.getSystemWindowInsetBottom();
                if (Build.VERSION.SDK_INT >= 28 && in.getDisplayCutout() != null) {
                    android.view.DisplayCutout c = in.getDisplayCutout();
                    l = Math.max(l, c.getSafeInsetLeft()); t = Math.max(t, c.getSafeInsetTop());
                    r = Math.max(r, c.getSafeInsetRight()); b = Math.max(b, c.getSafeInsetBottom());
                }
            }
            v.setPadding(l, t, r, b);
            return in;
        });
        setContentView(root);
        if (saved != null) web.restoreState(saved);
        else web.loadUrl(HOME);
    }

    private void liftSplash() {
        if (Build.VERSION.SDK_INT >= 31 && splash != null) ((android.window.SplashScreenView) splash).remove();
        splash = null;
    }

    /** Draw behind the system bars on every Android version, so the insets above decide the gaps. */
    @SuppressWarnings("deprecation")
    private void edgeToEdge() {
        android.view.Window w = getWindow();
        w.setStatusBarColor(Color.TRANSPARENT);
        w.setNavigationBarColor(Color.TRANSPARENT);
        if (Build.VERSION.SDK_INT >= 29) { w.setNavigationBarContrastEnforced(false); w.setStatusBarContrastEnforced(false); }
        if (Build.VERSION.SDK_INT >= 28) {
            WindowManager.LayoutParams lp = w.getAttributes();
            lp.layoutInDisplayCutoutMode = Build.VERSION.SDK_INT >= 30
                ? WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
                : WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            w.setAttributes(lp);
        }
        if (Build.VERSION.SDK_INT >= 30) w.setDecorFitsSystemWindows(false);
        else w.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE
            | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    /** The strips around the page: the top half in one colour, the bottom half in the other. */
    private final class Strips extends android.graphics.drawable.Drawable {
        private final android.graphics.Paint paint = new android.graphics.Paint();
        @Override public void draw(android.graphics.Canvas c) {
            android.graphics.Rect b = getBounds();
            paint.setColor(topColor);
            c.drawRect(b.left, b.top, b.right, b.centerY(), paint);
            paint.setColor(bottomColor);
            c.drawRect(b.left, b.centerY(), b.right, b.bottom, paint);
        }
        @Override public void setAlpha(int a) { }
        @Override public void setColorFilter(android.graphics.ColorFilter f) { }
        @Override public int getOpacity() { return android.graphics.PixelFormat.OPAQUE; }
    }

    /** The page's colours for those strips, with dark or light clock icons to match. */
    @SuppressWarnings("deprecation")
    private void paintBars(int top, int bottom) {
        topColor = top;
        bottomColor = bottom;
        if (root != null) root.invalidate();
        boolean light = (Color.red(top) * 299 + Color.green(top) * 587 + Color.blue(top) * 114) / 1000 > 150;
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController c = getWindow().getInsetsController();
            if (c != null) {
                int m = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                c.setSystemBarsAppearance(light ? m : 0, m);
            }
        } else {
            View d = getWindow().getDecorView();
            int f = d.getSystemUiVisibility();
            int m = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | (Build.VERSION.SDK_INT >= 26 ? View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR : 0);
            d.setSystemUiVisibility(light ? f | m : f & ~m);
        }
    }

    static boolean isApp(Uri u) {
        return "https".equals(u.getScheme()) && APP_HOST.equals(u.getHost());
    }

    private static final Map<String, String> TYPES = new HashMap<>();
    static {
        TYPES.put("html", "text/html");
        TYPES.put("js", "text/javascript");
        TYPES.put("css", "text/css");
        TYPES.put("json", "application/json");
        TYPES.put("png", "image/png");
        TYPES.put("svg", "image/svg+xml");
        TYPES.put("woff2", "font/woff2");
        TYPES.put("woff", "font/woff");
    }

    /** A file of the bundled UI. Paths with no extension are app routes: they get the page. */
    private WebResourceResponse asset(String path) {
        if (path == null || path.isEmpty() || path.equals("/")) path = "/index.html";
        if (path.contains("..")) return notFound();
        String last = path.substring(path.lastIndexOf('/') + 1);
        if (!last.contains(".")) path = "/index.html";
        String ext = path.substring(path.lastIndexOf('.') + 1);
        String type = TYPES.containsKey(ext) ? TYPES.get(ext) : "application/octet-stream";
        try {
            InputStream in = getAssets().open("www" + path);
            WebResourceResponse r = new WebResourceResponse(type, type.startsWith("text/") ? "utf-8" : null, in);
            Map<String, String> h = new HashMap<>();
            h.put("Cache-Control", "no-cache");
            h.put("X-Content-Type-Options", "nosniff");
            r.setResponseHeaders(h);
            return r;
        } catch (IOException e) {
            return notFound();
        }
    }

    private static WebResourceResponse notFound() {
        WebResourceResponse r = new WebResourceResponse("text/plain", "utf-8", new java.io.ByteArrayInputStream(new byte[0]));
        r.setStatusCodeAndReasonPhrase(404, "Not Found");
        return r;
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        if (i.getBooleanExtra(SAVED, false)) save("open");
    }

    @Override
    protected void onStart() {
        super.onStart();
        onScreen = true;
        SaveService.appOpened(this);
    }

    @Override
    protected void onStop() {
        onScreen = false;
        super.onStop();
    }

    // No web.onPause() here: pausing the page would stop the music when the screen goes off.

    @Override
    public void onBackPressed() {
        if (visualsFull) {
            setVisualsFull(false);
            web.evaluateJavascript("window.dispatchEvent(new Event('mydj-exit-full'))", null);
            return;
        }
        // The page closes a sheet or returns to Playing. With nothing to close: keep playing, like a music app.
        web.evaluateJavascript("!!(window.mydjBack && window.mydjBack())", done -> {
            if (!"true".equals(done)) moveTaskToBack(true);
        });
    }

    @Override
    protected void onDestroy() {
        if (live == this) live = null;
        stopDisplay();
        stopService(new Intent(this, PlaybackService.class));
        SaveService.finish(this, null, null);   // the page did the copying; it carries on at the next start
        web.destroy();
        super.onDestroy();
    }

    private void setVisualsFull(boolean full) {
        visualsFull = full;
        web.setKeepScreenOn(full || presentation != null);
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController c = getWindow().getInsetsController();
            if (c == null) return;
            if (full) {
                c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                c.hide(WindowInsets.Type.systemBars());
            } else c.show(WindowInsets.Type.systemBars());
        } else {
            View decor = getWindow().getDecorView();
            int flags = View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_FULLSCREEN
                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION;
            int ui = decor.getSystemUiVisibility();
            decor.setSystemUiVisibility(full ? ui | flags : ui & ~flags);
        }
    }

    private void stopDisplay() {
        returningFromCast = false;
        if (presentation != null) presentation.dismiss();
    }

    private Display[] displays() {
        return getSystemService(DisplayManager.class).getDisplays(DisplayManager.DISPLAY_CATEGORY_PRESENTATION);
    }

    private void chooseDisplay() {
        if (!ours || isFinishing() || isDestroyed()) return;
        Display[] choices = displays();
        AlertDialog.Builder picker = new AlertDialog.Builder(this).setTitle("Cast visuals");
        if (choices.length > 0) {
            String[] names = new String[choices.length];
            for (int i = 0; i < choices.length; i++) names[i] = choices[i].getName();
            picker.setItems(names, (dialog, i) -> showDisplay(choices[i]));
        } else {
            picker.setMessage("Connect a display in Android Cast, then return here. Some devices mirror your entire phone, including notifications. Stop mirroring in Android Cast.");
        }
        picker.setPositiveButton("Android Cast", (dialog, i) -> {
            try {
                returningFromCast = true;
                startActivity(new Intent(Settings.ACTION_CAST_SETTINGS));
            } catch (RuntimeException unavailable) {
                returningFromCast = false;
                Toast.makeText(this, "Open Cast or Smart View in Quick Settings.", Toast.LENGTH_LONG).show();
            }
        }).setNegativeButton("Cancel", null).show();
    }

    @Override protected void onResume() {
        super.onResume();
        if (returningFromCast) {
            returningFromCast = false;
            if (displays().length > 0) chooseDisplay();
            else Toast.makeText(this, "For screen mirroring, use full screen in Visuals.", Toast.LENGTH_LONG).show();
        }
    }

    private void notifyDisplay(String channel) {
        if (!ours || isDestroyed()) return;
        web.evaluateJavascript("window.dispatchEvent(new CustomEvent('mydj-display',{detail:"
            + org.json.JSONObject.quote(channel) + "}))", null);
    }

    private void showDisplay(Display display) {
        if (!ours || presentation != null || !display.isValid()) return;
        Presentation screen = new Presentation(this, display);
        String channel = java.util.UUID.randomUUID().toString();
        // This WebView receives drawing data only. No native bridge or remote pages.
        WebView output = new WebView(screen.getContext());
        output.setBackgroundColor(Color.rgb(11, 12, 13));
        output.getSettings().setJavaScriptEnabled(true);
        output.getSettings().setAllowFileAccess(false);
        output.getSettings().setAllowContentAccess(false);
        output.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                return true;
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest req) {
                Uri u = req.getUrl();
                return isApp(u) ? asset(u.getPath()) : notFound();
            }
        });
        FrameLayout surface = new FrameLayout(screen.getContext());
        surface.addView(output, new FrameLayout.LayoutParams(-1, -1));
        screen.setContentView(surface);
        screen.setOnDismissListener(dialog -> {
            surface.removeView(output);
            output.destroy();
            if (presentation == screen && !isDestroyed()) {
                presentation = null;
                web.setKeepScreenOn(visualsFull);
                notifyDisplay("");
            }
        });
        try {
            screen.show();
            presentation = screen;
            web.setKeepScreenOn(true);
            notifyDisplay(channel);
            output.loadUrl(HOME + "visualizer?display=" + channel);
        } catch (WindowManager.InvalidDisplayException | WindowManager.BadTokenException e) {
            surface.removeView(output);
            output.destroy();
            Toast.makeText(this, "Display unavailable. Reconnect and try again.", Toast.LENGTH_LONG).show();
        }
    }

    /** Commands from the bundled phone interface. */
    final class Bridge {
        /** A small vibration. Android's own touch feedback setting decides whether it is felt. */
        @JavascriptInterface
        public void haptic(String kind) {
            if (!ours || kind == null) return;
            boolean v34 = Build.VERSION.SDK_INT >= 34, v30 = Build.VERSION.SDK_INT >= 30;
            final int k;
            switch (kind) {
                case "tap": k = HapticFeedbackConstants.CONTEXT_CLICK; break;
                case "on": k = v34 ? HapticFeedbackConstants.TOGGLE_ON : HapticFeedbackConstants.CONTEXT_CLICK; break;
                case "off": k = v34 ? HapticFeedbackConstants.TOGGLE_OFF : HapticFeedbackConstants.CONTEXT_CLICK; break;
                case "tick": k = v34 ? HapticFeedbackConstants.SEGMENT_FREQUENT_TICK : HapticFeedbackConstants.CLOCK_TICK; break;
                case "good": k = v30 ? HapticFeedbackConstants.CONFIRM : HapticFeedbackConstants.LONG_PRESS; break;
                case "bad": k = v30 ? HapticFeedbackConstants.REJECT : HapticFeedbackConstants.LONG_PRESS; break;
                default: return;
            }
            runOnUiThread(() -> root.performHapticFeedback(k));
        }

        /** A mix is being saved: name, stage (mixing, copying, waiting), percent. */
        @JavascriptInterface
        public void saving(String json) {
            if (!ours || json == null || json.length() > 4096) return;
            try {
                org.json.JSONObject o = new org.json.JSONObject(json);
                String name = o.getString("name"), stage = o.getString("stage");
                int percent = Math.max(0, Math.min(100, o.optInt("percent")));
                runOnUiThread(() -> { if (!isDestroyed()) SaveService.progress(MainActivity.this, name, stage, percent); });
            } catch (org.json.JSONException bad) { /* nothing to show */ }
        }

        /** The save is over: result (done, failed, cancelled), name, why. */
        @JavascriptInterface
        public void saved(String json) {
            if (!ours || json == null || json.length() > 4096) return;
            try {
                org.json.JSONObject o = new org.json.JSONObject(json);
                String result = o.getString("result"), name = o.optString("name"), why = o.optString("why");
                runOnUiThread(() -> {
                    boolean tell = !onScreen && !result.equals("cancelled");
                    boolean done = result.equals("done");
                    SaveService.finish(MainActivity.this, !tell ? null : done ? name + " is saved" : name + " could not be saved",
                        done ? "It plays without your PC and without the internet" : why);
                });
            } catch (org.json.JSONException bad) { /* nothing to show */ }
        }

        /** True once, when a tap on a saving notification started the app. */
        @JavascriptInterface
        public boolean wantsSaved() {
            boolean w = wantsSaved;
            wantsSaved = false;
            return ours && w;
        }

        /** The page is there with its opening in place: lift the splash once that is on screen. */
        @JavascriptInterface
        public void opened() {
            if (ours) runOnUiThread(() -> web.postVisualStateCallback(1, new WebView.VisualStateCallback() {
                @Override public void onComplete(long id) {
                    if (isDestroyed()) return;
                    opened = true;
                    liftSplash();
                    web.evaluateJavascript("window.dispatchEvent(new Event('mydj-open'))", null);
                }
            }));
        }

        /** How far the middle of the screen (the splash icon) is from the middle of the page, as "x,y" in dp. */
        @JavascriptInterface
        public String splashShift() {
            float d = getResources().getDisplayMetrics().density * 2;
            return (root.getPaddingRight() - root.getPaddingLeft()) / d + "," + (root.getPaddingBottom() - root.getPaddingTop()) / d;
        }

        @JavascriptInterface
        public void visualsFull(boolean full) {
            if (ours) runOnUiThread(() -> { if (ours) setVisualsFull(full); });
        }

        @JavascriptInterface
        public void castVisuals(boolean on) {
            if (ours) runOnUiThread(() -> {
                if (!on) stopDisplay();
                else if (ours && presentation == null) chooseDisplay();
            });
        }

        @JavascriptInterface
        public void playing(boolean on) {
            if (!ours) return;
            Intent i = new Intent(MainActivity.this, PlaybackService.class);
            if (on) startForegroundService(i);
            else stopService(i);
        }

        /** What is playing, for the lock screen: title, subtitle, duration, position, playing, speed, canNext. */
        @JavascriptInterface
        public void nowPlaying(String json) {
            if (!ours || json == null || json.length() > 4096) return;
            final PlaybackService.Now n = new PlaybackService.Now();
            try {
                org.json.JSONObject o = new org.json.JSONObject(json);
                n.title = o.optString("title", n.title);
                n.subtitle = o.optString("subtitle", n.subtitle);
                n.durationMs = Math.round(o.optDouble("duration", 0) * 1000);
                n.positionMs = Math.max(0, Math.round(o.optDouble("position", 0) * 1000));
                n.speed = (float) Math.max(0.25, Math.min(4, o.optDouble("speed", 1)));
                n.playing = o.optBoolean("playing");
                n.canNext = o.optBoolean("canNext");
            } catch (org.json.JSONException bad) {
                return;
            }
            runOnUiThread(() -> PlaybackService.update(n));
        }

        /** The page's background colour, as #rrggbb, for the bars around it. */
        @JavascriptInterface
        public void theme(String hex) {
            if (!ours || hex == null || !hex.matches("#[0-9a-fA-F]{6}")) return;
            int c = Color.parseColor(hex);
            runOnUiThread(() -> paintBars(c, c));
        }

        /** The same for the two strips apart: behind the clock, and behind the gesture bar. */
        @JavascriptInterface
        public void bars(String top, String bottom) {
            String ok = "#[0-9a-fA-F]{6}";
            if (!ours || top == null || bottom == null || !top.matches(ok) || !bottom.matches(ok)) return;
            int t = Color.parseColor(top), b = Color.parseColor(bottom);
            runOnUiThread(() -> paintBars(t, b));
        }
    }
}
