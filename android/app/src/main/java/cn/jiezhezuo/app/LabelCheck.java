package cn.jiezhezuo.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.text.InputType;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.google.android.gms.tasks.Tasks;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.TextRecognition;
import com.google.mlkit.vision.text.TextRecognizer;
import com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** A label can highlight one existing choice. It cannot select a clip or change progress. */
final class LabelCheck {
    private final Activity owner;
    private final TextView hint;
    private final Button camera, gallery, input;
    private final Set<String> catalog = new HashSet<>();
    private final Map<String, View> rows = new HashMap<>();

    LabelCheck(Activity owner, LinearLayout container, JSONArray parts, Runnable take, Runnable pick)
            throws JSONException {
        this.owner = owner;
        for (int i = 0; i < parts.length(); i++) {
            JSONObject part = parts.getJSONObject(i);
            if (!part.isNull("manufacturer_code")) catalog.add(part.getString("manufacturer_code"));
        }
        View panel = owner.getLayoutInflater().inflate(R.layout.label_tools, container, false);
        hint = panel.findViewById(R.id.label_hint);
        camera = panel.findViewById(R.id.label_camera);
        gallery = panel.findViewById(R.id.label_gallery);
        input = panel.findViewById(R.id.label_input);
        camera.setOnClickListener(v -> take.run());
        gallery.setOnClickListener(v -> pick.run());
        input.setOnClickListener(v -> enterCode());
        container.addView(panel);
    }

    void addRow(String code, View row) {
        rows.put(code, row);
    }

    private void enterCode() {
        EditText field = new EditText(owner);
        field.setSingleLine(true);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        field.setHint("包装上的完整编号");
        int inset = Math.round(24 * owner.getResources().getDisplayMetrics().density);
        AlertDialog dialog = new AlertDialog.Builder(owner).setTitle("输入厂家原编号")
                .setMessage("保留前导零、大小写及符号。")
                .setNegativeButton("取消", null).setPositiveButton("核对", null).create();
        dialog.setView(field, inset, 0, inset, 0);
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String code = field.getText().toString().trim();
            if (!rows.containsKey(code)) {
                highlight(null);
                String message = catalog.contains(code) ? "属于其他零件，请核对点选位置" : "未找到完整编号，请核对输入";
                hint.setText(message);
                // A floating EditText error can obscure both dialog buttons on narrow screens.
                dialog.setMessage(message);
                field.selectAll();
                return;
            }
            dialog.dismiss();
            report(Collections.singleton(code));
        });
    }

    private void highlight(String code) {
        for (Map.Entry<String, View> entry : rows.entrySet()) {
            View row = entry.getValue();
            boolean hit = entry.getKey().equals(code);
            row.setBackgroundTintList(hit ? ColorStateList.valueOf(0xFFD5F5E6) : null);
            TextView label = row.findViewById(R.id.part_code);
            label.setText((hit ? "编号匹配  " : "厂家编号 ") + entry.getKey());
        }
    }

    private void busy(boolean reading) {
        camera.setEnabled(!reading);
        gallery.setEnabled(!reading);
        input.setEnabled(!reading);
    }

    void reading() {
        busy(true);
        highlight(null);
        hint.setText("正在手机上读取包装编号…");
    }

    // Only called on the worker thread. Release the model after each requested scan.
    Set<String> scan(Bitmap bitmap) throws ExecutionException, InterruptedException, TimeoutException {
        TextRecognizer reader = TextRecognition.getClient(new ChineseTextRecognizerOptions.Builder().build());
        try {
            String text = Tasks.await(reader.process(InputImage.fromBitmap(bitmap, 0)), 20, TimeUnit.SECONDS)
                    .getText();
            return PartCodes.readLabel(text, catalog);
        } finally {
            reader.close();
        }
    }

    void failed() {
        busy(false);
        highlight(null);
        hint.setText("未能读取标签，请重拍或手输编号。");
    }

    void report(Set<String> matches) {
        busy(false);
        String code = matches.size() == 1 ? matches.iterator().next() : null;
        View row = rows.get(code);
        highlight(code);
        if (matches.isEmpty()) {
            hint.setText("没有读到清单中的完整编号。请靠近重拍或手输编号。");
        } else if (matches.size() > 1) {
            hint.setText("读到多个编号。请只拍一个标签或手输编号。");
        } else if (row == null) {
            hint.setText("编号 " + code + " 属于其他零件，请核对包装或重新点选。");
        } else if (!row.findViewById(R.id.choose).isEnabled()) {
            hint.setText("编号 " + code + " 匹配，但当前操作暂无对应片段。");
        } else {
            hint.setText("匹配到 " + code + "，请核对尺寸后再选。");
            row.post(() -> row.requestRectangleOnScreen(new android.graphics.Rect(0, 0,
                    row.getWidth(), row.getHeight()), false));
        }
    }
}
