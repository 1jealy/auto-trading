package io.github.coinmonitor;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.text.InputType;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** 서버의 모의 투자 화면을 여는 껍데기. 계산·기록·주문 기능은 없고, 웹 화면에 휴대폰 기능을 넘겨주지 않는다. */
public final class MainActivity extends Activity {
    private static final Pattern RGB = Pattern.compile("rgba?\\((\\d+), (\\d+), (\\d+)");
    private FrameLayout root;
    private WebView web;
    private LinearLayout offline;
    private String server;
    private int page;  // 지금 화면 바탕색
    private boolean failed;
    private boolean shown;
    private long lastGone = -60_000;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        root = new FrameLayout(this);
        page = getColor(R.color.page);
        web = makeWeb();
        root.addView(offline = offlineView(), new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);
        root.setOnApplyWindowInsetsListener((v, in) -> {  // 상태 표시줄·아래 막대·키보드에 가리지 않게
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(i.left, i.top, i.right, i.bottom);
                return WindowInsets.CONSUMED;
            }
            v.setPadding(in.getSystemWindowInsetLeft(), in.getSystemWindowInsetTop(), in.getSystemWindowInsetRight(), in.getSystemWindowInsetBottom());
            return in.consumeSystemWindowInsets();
        });
        if (Build.VERSION.SDK_INT >= 30) getWindow().setDecorFitsSystemWindows(false);
        if (Build.VERSION.SDK_INT >= 28) {  // 카메라 구멍 옆이 검게 남지 않게
            WindowManager.LayoutParams w = getWindow().getAttributes();
            w.layoutInDisplayCutoutMode = Build.VERSION.SDK_INT >= 30
                    ? WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS : WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            getWindow().setAttributes(w);
        }
        paint(page);

        if (Build.VERSION.SDK_INT >= 33) getOnBackInvokedDispatcher().registerOnBackInvokedCallback(0, this::back);

        String saved = getPreferences(MODE_PRIVATE).getString("server", null);
        server = Address.clean(saved != null ? saved : BuildConfig.SERVER_URL);
        if (server == null) ask(); else open();
    }

    private WebView makeWeb() {
        WebView web = new WebView(this);
        root.addView(web, 0, new FrameLayout.LayoutParams(-1, -1));  // 연결 안내보다 뒤
        web.setBackgroundColor(page);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);  // 밝기 선택 저장
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.setWebViewClient(new Client());
        web.setOnTouchListener((v, e) -> {  // 화면에서 밝기를 바꾸면 위아래 여백 색도 맞춘다
            if (e.getAction() == MotionEvent.ACTION_UP) v.postDelayed(this::matchColor, 350);
            return false;
        });
        return web;
    }

    private void open() {
        failed = false;
        web.loadUrl(server + "/paper.html");
    }

    private void retry() {
        if (server == null) { ask(); return; }
        failed = false;
        String now = web.getUrl();
        if (Address.inside(server, now)) web.reload(); else open();
    }

    private void ask() {
        EditText box = new EditText(this);
        box.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        box.setHint("https://");
        box.setText(server == null ? "https://" : server);
        FrameLayout pad = new FrameLayout(this);
        pad.setPadding(dp(20), dp(4), dp(20), 0);
        pad.addView(box);
        AlertDialog d = new AlertDialog.Builder(this).setTitle(R.string.ask).setMessage(R.string.ask_note).setView(pad)
                .setPositiveButton(R.string.save, null).setCancelable(server != null).create();
        d.setOnShowListener(x -> d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String a = Address.clean(box.getText().toString());
            if (a == null) { box.setError(getString(R.string.bad)); return; }
            getPreferences(MODE_PRIVATE).edit().putString("server", server = a).apply();
            d.dismiss();
            web.clearHistory();
            open();
        }));
        d.show();
    }

    private LinearLayout offlineView() {
        LinearLayout v = new LinearLayout(this);
        v.setOrientation(LinearLayout.VERTICAL);
        v.setGravity(Gravity.CENTER);
        v.setPadding(dp(32), dp(32), dp(32), dp(32));
        v.setBackgroundColor(getColor(R.color.page));
        TextView t = new TextView(this);
        t.setText(R.string.offline);
        t.setTextSize(16);
        t.setGravity(Gravity.CENTER);
        v.addView(t);
        for (int id : new int[] {R.string.retry, R.string.change}) {
            Button b = new Button(this);
            b.setText(id);
            b.setOnClickListener(x -> { if (id == R.string.retry) retry(); else ask(); });
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(dp(180), dp(52));
            p.topMargin = dp(id == R.string.retry ? 24 : 8);
            v.addView(b, p);
        }
        v.setVisibility(View.GONE);
        return v;
    }

    private int dp(int n) { return Math.round(n * getResources().getDisplayMetrics().density); }

    /** 상태 표시줄 뒤를 화면 바탕색으로 칠하고, 아이콘이 보이게 밝기를 맞춘다. */
    private void paint(int color) {
        page = color;
        root.setBackgroundColor(color);
        web.setBackgroundColor(color);
        boolean light = Color.luminance(color) > 0.5f;
        if (Build.VERSION.SDK_INT >= 30) {
            int bars = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            getWindow().getDecorView().getWindowInsetsController().setSystemBarsAppearance(light ? bars : 0, bars);
        } else {
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                    | (light ? View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR : 0));
        }
    }

    private void matchColor() {
        if (failed || offline.getVisibility() == View.VISIBLE) return;
        web.evaluateJavascript("getComputedStyle(document.body).backgroundColor", v -> {
            Matcher m = RGB.matcher(String.valueOf(v));
            boolean clear = v != null && v.contains("rgba") && v.contains(", 0)");  // 투명
            if (m.find() && !clear) paint(Color.rgb(Integer.parseInt(m.group(1)), Integer.parseInt(m.group(2)), Integer.parseInt(m.group(3))));
        });
    }

    private void back() {
        if (offline.getVisibility() != View.VISIBLE && web.canGoBack()) web.goBack(); else moveTaskToBack(true);
    }

    @Override
    @SuppressWarnings({"deprecation", "GestureBackNavigation"})
    public void onBackPressed() { back(); }  // 안드로이드 12 까지. 13부터는 위의 registerOnBackInvokedCallback

    @Override
    protected void onPause() {
        super.onPause();
        shown = false;
        CookieManager.getInstance().flush();  // 로그인 유지
        web.onPause();  // 안 볼 때는 시세를 새로 받지 않음
    }

    @Override
    protected void onResume() {
        super.onResume();
        shown = true;
        web.onResume();
        if (failed) retry();
    }

    @Override
    protected void onDestroy() {
        root.removeView(web);
        web.destroy();
        super.onDestroy();
    }

    private final class Client extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
            Uri u = r.getUrl();
            if (Address.inside(server, u.toString())) return false;
            if ("https".equals(u.getScheme()) || "http".equals(u.getScheme())) {
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, u).addCategory(Intent.CATEGORY_BROWSABLE));
                } catch (ActivityNotFoundException ignored) {  // 브라우저가 없는 기기
                }
            }
            return true;
        }

        @Override
        public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
            if (r.isForMainFrame()) fail();
        }

        @Override
        public void onReceivedHttpError(WebView v, WebResourceRequest r, WebResourceResponse p) {
            if (r.isForMainFrame() && p.getStatusCode() >= 500) fail();  // 서버가 다시 켜지는 중
        }

        /** 화면을 그리는 부품이 죽거나 메모리 부족으로 정리됐을 때. 처리하지 않으면 앱까지 꺼진다. */
        @Override
        public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) {
            root.removeView(v);
            v.destroy();
            if (v != web || isFinishing()) return true;
            web = makeWeb();
            long now = SystemClock.elapsedRealtime();
            boolean again = now - lastGone < 60_000;  // 1분 안에 또 죽으면 되풀이하지 않고 안내를 보인다
            lastGone = now;
            if (shown && !again) open(); else fail();  // 뒤에 있을 때 정리됐으면 돌아올 때(onResume) 다시 연다
            return true;
        }

        private void fail() {
            failed = true;
            offline.setVisibility(View.VISIBLE);
        }

        @Override
        public void onPageStarted(WebView v, String url, Bitmap icon) {
            if (!failed) return;
            offline.setVisibility(View.VISIBLE);
        }

        @Override
        public void onPageFinished(WebView v, String url) {
            if (failed) return;
            offline.setVisibility(View.GONE);
            matchColor();
        }
    }
}
