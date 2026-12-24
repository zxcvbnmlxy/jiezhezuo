package cn.jiezhezuo.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.*;
import android.graphics.*;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import android.view.View;
import android.widget.*;

import androidx.core.content.FileProvider;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;

import org.json.*;

import java.io.*;
import java.net.MalformedURLException;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.*;

public class MainActivity extends Activity {
    private static final int CAMERA = 41, GALLERY = 42, LABEL_CAMERA = 43, LABEL_GALLERY = 44;
    private final ExecutorService worker = Executors.newFixedThreadPool(2);
    private PhotoView photo;
    private Button connect, search, reset;
    private TextView hint, status, progress;
    private LinearLayout results;
    private SharedPreferences prefs;
    private Api api;
    private Api.Session session;
    private String done = "";
    private int generation;
    private int imageVersion;
    private boolean pending;
    private ClipPlayer player;
    private LabelCheck labels;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.main);
        ScrollView page = findViewById(R.id.page);
        ViewCompat.setOnApplyWindowInsetsListener(page, (v, insets) -> {
            Insets bars = insets.getInsets(WindowInsetsCompat.Type.systemBars()
                    | WindowInsetsCompat.Type.displayCutout());
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return insets;
        });
        prefs = getSharedPreferences("assembly", MODE_PRIVATE);
        photo = findViewById(R.id.photo);
        hint = findViewById(R.id.hint);
        connect = findViewById(R.id.connect);
        search = findViewById(R.id.search);
        results = findViewById(R.id.results);
        status = findViewById(R.id.status);
        progress = findViewById(R.id.progress);
        reset = findViewById(R.id.reset);
        photo.onSelection(() -> {
            invalidateResults();
            if (session != null && !session.isComplete(done)) {
                status.setText("已选中零件。查找时会将压缩照片和点位发送至当前服务。");
            }
        });
        connect.setOnClickListener(v -> configure());
        search.setOnClickListener(v -> search());
        findViewById(R.id.camera).setOnClickListener(v -> capture(CAMERA));
        findViewById(R.id.gallery).setOnClickListener(v -> pick(GALLERY));
        findViewById(R.id.demo).setOnClickListener(v -> loadPhoto(null));
        reset.setOnClickListener(v -> new AlertDialog.Builder(this)
                .setMessage("清除这版教程的装配进度？")
                .setNegativeButton("取消", null)
                .setPositiveButton("重新开始", (d, which) -> saveStep("")).show());
        loadPhoto(null);
        connectTo(prefs.getString("origin", Api.USB));
    }

    private void configure() {
        EditText address = new EditText(this);
        address.setSingleLine(true);
        address.setText(prefs.getString("origin", Api.USB));
        new AlertDialog.Builder(this).setTitle("连接教程服务")
                .setMessage("仅连接可信服务。照片会在查找时上传。\n使用 USB 时，在电脑上运行 adb reverse tcp:8002 tcp:8002。")
                .setView(address).setNegativeButton("取消", null)
                .setNeutralButton("USB 默认", (d, w) -> connectTo(Api.USB))
                .setPositiveButton("连接", (d, w) -> connectTo(address.getText().toString())).show();
    }

    private void connectTo(String address) {
        final Api next;
        try {
            next = new Api(address);
        } catch (MalformedURLException e) {
            status.setText("地址无效，请使用 HTTPS 或 USB 默认地址。");
            return;
        }
        api = next;
        session = null;
        done = "";
        invalidateResults();
        renderProgress();
        connect.setText("连接中…");
        status.setText("正在读取教程和模型状态…");
        worker.execute(() -> {
            try {
                Api.Session info = next.session();
                runOnUiThread(() -> {
                    if (isDestroyed() || api != next) return;
                    session = info;
                    prefs.edit().putString("origin", next.origin.toString()).apply();
                    done = prefs.getString(info.progressKey(), "");
                    if (info.progressLabel(done).isEmpty()) done = "";
                    connect.setText("visual".equals(info.mode) ? "AI 已连接" : "模拟模式");
                    status.setText("visual".equals(info.mode)
                            ? "已连接视觉检索，点选后即可查找。"
                            : "当前仅有模拟候选，未启用 AI 检索。");
                    renderProgress();
                    refresh();
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    if (isDestroyed() || api != next) return;
                    connect.setText("重新连接");
                    status.setText("未连上教程服务。检查电脑服务和 USB 连接，再点右上角重试。");
                });
            }
        });
    }

    private void pick(int request) {
        try {
            startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                    .addCategory(Intent.CATEGORY_OPENABLE).setType("image/*"), request);
        } catch (ActivityNotFoundException e) {
            status.setText("系统相册不可用，请尝试拍照。");
        }
    }

    private File cameraFile(int request) {
        return new File(getCacheDir(), request == LABEL_CAMERA ? "capture/label.jpg" : "capture/part.jpg");
    }

    private void capture(int request) {
        try {
            File target = cameraFile(request);
            if (!target.getParentFile().isDirectory() && !target.getParentFile().mkdirs()) {
                throw new IOException();
            }
            if (target.exists() && !target.delete()) throw new IOException();
            Uri output = FileProvider.getUriForFile(this, getPackageName() + ".camera", target);
            Intent camera = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
            camera.putExtra(MediaStore.EXTRA_OUTPUT, output);
            camera.setClipData(ClipData.newRawUri("photo", output));
            camera.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
            startActivityForResult(camera, request);
        } catch (IOException | RuntimeException e) {
            status.setText("无法打开相机，请从相册选图。");
        }
    }

    @Override protected void onActivityResult(int request, int code, Intent data) {
        super.onActivityResult(request, code, data);
        boolean label = request == LABEL_CAMERA || request == LABEL_GALLERY;
        Uri uri;
        if (request == CAMERA || request == LABEL_CAMERA) {
            if (code != RESULT_OK || (label && labels == null)) {
                cameraFile(request).delete();
                return;
            }
            uri = Uri.fromFile(cameraFile(request));
        } else if (request == GALLERY || request == LABEL_GALLERY) {
            if (code != RESULT_OK || data == null) return;
            uri = data.getData();
            if (uri == null || !"content".equals(uri.getScheme())) {
                status.setText("请从系统相册选择图片。");
                return;
            }
        } else return;
        if (label) readLabel(uri);
        else loadPhoto(uri);
    }

    private Bitmap decodePhoto(Uri uri) throws IOException {
        ImageDecoder.Source source = uri == null
                ? ImageDecoder.createSource(getAssets(), "query.png")
                : ImageDecoder.createSource(getContentResolver(), uri);
        return ImageDecoder.decodeBitmap(source, (decoder, info, ignored) -> {
            int w = info.getSize().getWidth(), h = info.getSize().getHeight();
            float scale = Math.min(1f, 1600f / Math.max(w, h));
            decoder.setTargetSize(Math.max(1, Math.round(w * scale)), Math.max(1, Math.round(h * scale)));
            decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
        });
    }

    private void readLabel(Uri uri) {
        // Keep the original assembly bitmap and point. A later query owns a different panel.
        LabelCheck target = labels;
        if (target == null) return;
        target.reading();
        worker.execute(() -> {
            try {
                Bitmap label;
                try {
                    label = decodePhoto(uri);
                } finally {
                    if ("file".equals(uri.getScheme())) cameraFile(LABEL_CAMERA).delete();
                }
                Set<String> matches = target.scan(label);
                runOnUiThread(() -> {
                    if (!isDestroyed() && labels == target) target.report(matches);
                });
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } catch (IOException | ExecutionException | TimeoutException | RuntimeException e) {
                runOnUiThread(() -> {
                    if (!isDestroyed() && labels == target) target.failed();
                });
            }
        });
    }

    private void loadPhoto(Uri uri) {
        if (uri != null && !"file".equals(uri.getScheme()) && !"content".equals(uri.getScheme())) {
            status.setText("无法读取此照片来源，请换一张照片。");
            return;
        }
        final int version = ++imageVersion;
        invalidateResults();
        photo.setEnabled(false);
        refresh();
        worker.execute(() -> {
            try {
                // Display and upload exactly the same orientation-corrected, bounded bitmap.
                Bitmap bitmap = decodePhoto(uri);
                runOnUiThread(() -> {
                    if (isDestroyed() || version != imageVersion) return;
                    photo.setPhoto(bitmap);
                    photo.setEnabled(true);
                    hint.setText(uri == null ? "合成示例图 · 点左侧内轴或右侧外壳" : "点一下照片中需要帮助的零件。");
                    if (session != null) status.setText("点选零件后，查找相应的教程片段。");
                    refresh();
                });
            } catch (IOException | RuntimeException e) {
                runOnUiThread(() -> {
                    if (isDestroyed() || version != imageVersion) return;
                    photo.setEnabled(true);
                    status.setText("无法读取这张照片，请重新选择。");
                    refresh();
                });
            } finally {
                if (Uri.fromFile(cameraFile(CAMERA)).equals(uri)) cameraFile(CAMERA).delete();
            }
        });
    }

    private void refresh() {
        boolean complete = session != null && session.isComplete(done);
        search.setEnabled(!complete && !pending && session != null && photo.isEnabled() && photo.selection() != null);
        search.setText(complete ? "已完成装配" : pending ? "正在查找…" : "查找装配片段");
        if (complete) status.setText("这套组件已装配完成。可以重新开始练习。");
    }

    private void invalidateResults() {
        generation++;
        labels = null;
        pending = false;
        results.removeAllViews();
        refresh();
    }

    private void search() {
        invalidateResults();
        final int ticket = generation;
        final Api client = api;
        final Api.Session tutorial = session;
        final Bitmap snapshot = photo.photo();
        final float[] point = photo.selection();
        final String confirmed = done;
        pending = true;
        refresh();
        status.setText("正在匹配点选区域…");
        worker.execute(() -> {
            try {
                JSONObject response = client.query(tutorial, snapshot, point, confirmed);
                runOnUiThread(() -> {
                    if (ticket != generation || isDestroyed()) return;
                    pending = false;
                    refresh();
                    try {
                        showResults(response);
                    } catch (JSONException e) {
                        invalidResults();
                    }
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    if (ticket != generation || isDestroyed()) return;
                    pending = false;
                    refresh();
                    status.setText(error.getClass() == IOException.class
                            ? error.getMessage() : "连接中断。照片和点位已保留，可直接重试。");
                });
            }
        });
    }

    private void renderProgress() {
        reset.setVisibility(done.isEmpty() ? View.GONE : View.VISIBLE);
        progress.setText(session == null ? "" : done.isEmpty()
                ? "教程 " + session.version + "  ·  " + session.steps.length() + " 个步骤"
                : "已做到「" + session.progressLabel(done) + "」");
    }

    private void saveStep(String step) {
        done = step;
        prefs.edit().putString(session.progressKey(), step).apply();
        invalidateResults();
        renderProgress();
        if (!session.isComplete(step)) {
            status.setText(step.isEmpty() ? "进度已重置，点选零件开始查找。"
                    : "已保存进度，下一次查找会跳过已完成的步骤。");
        }
    }

    private void showPartChoices(JSONArray choices) throws JSONException {
        results.removeAllViews();
        status.setText("外形相似，请核对厂家编号或量好尺寸再选。标签照片仅在手机上识别。");
        labels = new LabelCheck(this, results, session.parts,
                () -> capture(LABEL_CAMERA), () -> pick(LABEL_GALLERY));
        for (int i = 0; i < choices.length(); i++) {
            JSONObject choice = choices.getJSONObject(i);
            JSONObject part = choice.getJSONObject("part");
            JSONArray clips = choice.getJSONArray("clips");
            View row = getLayoutInflater().inflate(R.layout.part_choice, results, false);
            String title = part.getString("name") + "  ·  " + part.getString("specification");
            String code = "厂家编号 " + part.getString("manufacturer_code");
            labels.addRow(part.getString("manufacturer_code"), row);
            ((TextView) row.findViewById(R.id.part_size)).setText(title);
            ((TextView) row.findViewById(R.id.part_code)).setText(code);
            Button choose = row.findViewById(R.id.choose);
            choose.setContentDescription("选择 " + title + " " + code);
            if (clips.length() == 0) {
                choose.setText("暂无片段");
                choose.setEnabled(false);
            } else {
                choose.setOnClickListener(v -> {
                    labels = null;
                    results.removeAllViews();
                    status.setText("已选 " + title + "，请核对下方操作。");
                    try {
                        showClips(clips, false);
                        Button back = new Button(this);
                        back.setText("重新选择规格");
                        back.setOnClickListener(b -> {
                            try {
                                showPartChoices(choices);
                            } catch (JSONException e) {
                                invalidResults();
                            }
                        });
                        results.addView(back);
                    } catch (JSONException e) {
                        invalidResults();
                    }
                });
            }
            results.addView(row);
        }
        revealResults();
    }

    private void invalidResults() {
        labels = null;
        results.removeAllViews();
        status.setText("返回的片段信息不完整，请重新连接。");
    }

    private void showResults(JSONObject response) throws JSONException {
        String result = response.getString("status");
        if ("choose_part".equals(result)) {
            showPartChoices(response.getJSONArray("part_choices"));
            return;
        }
        if ("completed".equals(result)) {
            status.setText("这套组件已装配完成。可以重新开始练习。");
            return;
        }
        if ("need_retake".equals(result)) {
            status.setText("没看清这个零件。请靠近拍摄，或重新点选有细节的位置。");
            return;
        }
        boolean review = "review".equals(result);
        JSONArray clips = review ? new JSONArray().put(response.getJSONObject("review_clip"))
                : response.getJSONArray("candidates");
        status.setText(review ? "你点的部位更像已完成的步骤。回看不会改变进度。"
                : "fixture".equals(session.mode) ? "模拟候选 · 未使用 AI"
                : "matched".equals(result) ? "找到相关片段，请核对装配动作。" : "有多个可能的步骤，请先核对。");
        showClips(clips, review);
    }

    private void showClips(JSONArray clips, boolean review) throws JSONException {
        for (int i = 0; i < clips.length(); i++) {
            JSONObject clip = clips.getJSONObject(i);
            String action = clip.getString("action_name");
            String code = clip.isNull("manufacturer_code") ? "" : clip.getString("manufacturer_code");
            String size = clip.isNull("specification") ? "" : clip.getString("specification");
            String label = code.isEmpty() ? size : "厂家编号 " + code + (size.isEmpty() ? "" : "  ·  " + size);
            String step = clip.getString("step_id");
            int start = clip.getInt("start_ms"), end = clip.getInt("end_ms");
            if (start < 0 || end <= start) throw new JSONException("interval");
            View row = getLayoutInflater().inflate(R.layout.candidate, results, false);
            if (!label.isEmpty()) {
                TextView partLabel = row.findViewById(R.id.part_label);
                partLabel.setText(label);
                partLabel.setVisibility(View.VISIBLE);
            }
            ((TextView) row.findViewById(R.id.action)).setText(action);
            ((TextView) row.findViewById(R.id.time)).setText(time(start) + " – " + time(end));
            Button play = row.findViewById(R.id.play);
            if (review || clip.optBoolean("review_only")) {
                play.setText("回看这一步");
                row.findViewById(R.id.confirm).setVisibility(View.GONE);
            }
            if (session.video == null) {
                play.setText("暂无原片");
                play.setEnabled(false);
            } else {
                play.setOnClickListener(v -> {
                    player = new ClipPlayer(this, action, session.video.toString(), start, end);
                    player.show();
                });
            }
            if (!review && !clip.optBoolean("review_only")) {
                row.findViewById(R.id.confirm).setOnClickListener(v -> new AlertDialog.Builder(this)
                        .setTitle("已完成「" + action + "」？")
                        .setMessage((label.isEmpty() ? "" : label + "\n") + "确认后将跳过这一步和之前的装配步骤。")
                        .setNegativeButton("取消", null).setPositiveButton("确认完成", (d, w) -> saveStep(step)).show());
            }
            results.addView(row);
        }
        revealResults();
    }

    private void revealResults() {
        ScrollView page = findViewById(R.id.page);
        // Keep the first candidate in view on short screens, even with three matches.
        page.post(() -> {
            if (results.getChildCount() == 0) return;
            int room = page.getHeight() - page.getPaddingTop() - page.getPaddingBottom();
            int target = page.getChildAt(0).getHeight() - room;
            page.smoothScrollTo(0, Math.max(0, Math.min(status.getTop(), target)));
        });
    }

    static String time(int ms) {
        return String.format(Locale.ROOT, "%02d:%02d.%d", ms / 60000, ms / 1000 % 60, ms / 100 % 10);
    }

    @Override protected void onStop() {
        if (player != null) player.dismiss();
        super.onStop();
    }

    @Override protected void onDestroy() {
        generation++;
        worker.shutdownNow();
        super.onDestroy();
    }
}
