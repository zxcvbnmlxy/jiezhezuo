package cn.jiezhezuo.app;

import android.graphics.Bitmap;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.UUID;

final class Api {
    static final String USB = "http://127.0.0.1:8002";
    final URL origin;

    Api(String address) throws MalformedURLException {
        origin = new URL(address.trim());
        if (!allowed(origin) || !origin.getFile().matches("/?") || origin.getRef() != null) {
            throw new MalformedURLException("请填 HTTPS 服务地址，或使用 USB 默认地址");
        }
    }

    private static boolean allowed(URL target) {
        String host = target.getHost();
        return !host.isEmpty() && target.getUserInfo() == null
                && ("https".equals(target.getProtocol()) || ("http".equals(target.getProtocol())
                && ("127.0.0.1".equals(host) || "10.0.2.2".equals(host))));
    }

    static final class Session {
        final String id, version, mode;
        final URL video;
        final JSONArray steps, parts;

        Session(URL origin, JSONObject response) throws JSONException, IOException {
            JSONObject tutorial = response.getJSONObject("tutorial");
            id = tutorial.getString("tutorial_id");
            version = tutorial.getString("video_version");
            steps = tutorial.getJSONArray("steps");
            parts = tutorial.getJSONArray("parts");
            mode = response.getString("retrieval_mode");
            video = tutorial.isNull("video_url") ? null : new URL(origin, tutorial.getString("video_url"));
            if (video != null && !allowed(video)) throw new IOException("该视频地址不可用");
        }

        boolean isComplete(String confirmed) {
            if (confirmed.isEmpty()) return false;
            for (int i = steps.length() - 1; i >= 0; i--) {
                JSONObject item = steps.optJSONObject(i);
                if (item != null && "assemble".equals(item.optString("intent"))) {
                    return confirmed.equals(item.optString("step_id"));
                }
            }
            return false;
        }

        String progressKey() {
            return "progress/" + id + "/" + version;
        }

        String progressLabel(String step) {
            for (int i = 0; i < steps.length(); i++) {
                JSONObject item = steps.optJSONObject(i);
                if (item == null || !step.equals(item.optString("step_id"))) continue;
                String name = item.optString("name");
                for (int j = 0; j < parts.length(); j++) {
                    JSONObject part = parts.optJSONObject(j);
                    if (part != null && item.optString("part_id").equals(part.optString("part_id"))
                            && !part.isNull("manufacturer_code")) {
                        return name + " · " + part.optString("manufacturer_code");
                    }
                }
                return name;
            }
            return "";
        }
    }

    Session session() throws IOException, JSONException {
        HttpURLConnection connection = connect("/api/v1/session");
        try {
            return new Session(origin, read(connection));
        } finally {
            connection.disconnect();
        }
    }

    private HttpURLConnection connect(String path) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(origin, path).openConnection();
        connection.setInstanceFollowRedirects(false);
        connection.setUseCaches(false);
        connection.setConnectTimeout(4500);
        connection.setReadTimeout(15000);
        return connection;
    }

    private JSONObject read(HttpURLConnection connection) throws IOException, JSONException {
        int code = connection.getResponseCode();
        if (code != 200) {
            switch (code) {
                case 404: throw new IOException("教程已更换或服务版本过旧，请重新连接");
                case 413: case 415: case 422: throw new IOException("请换一张清晰的照片后重试");
                case 502: case 503: throw new IOException("当前视觉索引不可用，请检查模型后重试");
                default: throw new IOException("服务响应异常（" + code + "），请重试");
            }
        }
        try (InputStream input = connection.getInputStream()) {
            ByteArrayOutputStream body = new ByteArrayOutputStream();
            byte[] buffer = new byte[8192];
            int n;
            while ((n = input.read(buffer)) != -1) {
                if (body.size() + n > 1024 * 1024) throw new IOException("教程数据过大");
                body.write(buffer, 0, n);
            }
            return new JSONObject(body.toString("UTF-8"));
        }
    }

    private static void field(OutputStream out, String boundary, String name, String value)
            throws IOException {
        out.write(("--" + boundary + "\r\nContent-Disposition: form-data; name=\"" + name
                + "\"\r\n\r\n" + value + "\r\n").getBytes(StandardCharsets.UTF_8));
    }

    JSONObject query(Session session, Bitmap photo, float[] point, String done)
            throws IOException, JSONException {
        HttpURLConnection connection = connect("/api/v1/clip-queries");
        String boundary = UUID.randomUUID().toString();
        try {
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setChunkedStreamingMode(16384);
            connection.setRequestProperty("Content-Type", "multipart/form-data; boundary=" + boundary);
            try (OutputStream out = new BufferedOutputStream(connection.getOutputStream())) {
                field(out, boundary, "tutorial_id", session.id);
                field(out, boundary, "video_version", session.version);
                field(out, boundary, "intent", "assemble");
                if (!done.isEmpty()) field(out, boundary, "confirmed_step_id", done);
                field(out, boundary, "x", Float.toString(point[0]));
                field(out, boundary, "y", Float.toString(point[1]));
                out.write(("--" + boundary + "\r\nContent-Disposition: form-data; name=\"photo\";"
                        + " filename=\"part.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n")
                        .getBytes(StandardCharsets.US_ASCII));
                if (!photo.compress(Bitmap.CompressFormat.JPEG, 92, out)) {
                    throw new IOException("图片转换失败，请重新选图");
                }
                out.write(("\r\n--" + boundary + "--\r\n").getBytes(StandardCharsets.US_ASCII));
            }
            JSONObject response = read(connection);
            if (!session.id.equals(response.getString("tutorial_id"))
                    || !session.version.equals(response.getString("video_version"))
                    || !session.mode.equals(response.getString("retrieval_mode"))) {
                throw new IOException("教程或模型已切换，请重新连接");
            }
            return response;
        } finally {
            connection.disconnect();
        }
    }
}
