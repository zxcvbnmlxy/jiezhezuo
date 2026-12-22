package cn.jiezhezuo.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.media.MediaPlayer;
import android.net.Uri;
import android.view.View;
import android.widget.*;

final class ClipPlayer {
    private final AlertDialog dialog;
    private final VideoView video;
    private final Button control;
    private final TextView position;
    private final String url;
    private final int start, end;
    private boolean finished;

    ClipPlayer(Activity activity, String name, String url, int start, int end) {
        this.start = start;
        this.end = end;
        this.url = url;
        View layout = activity.getLayoutInflater().inflate(R.layout.player, null);
        video = layout.findViewById(R.id.video);
        control = layout.findViewById(R.id.control);
        position = layout.findViewById(R.id.position);
        dialog = new AlertDialog.Builder(activity).setTitle(name).setView(layout)
                .setNegativeButton("返回装配", null).create();
        dialog.setOnDismissListener(d -> {
            video.removeCallbacks(tick);
            video.stopPlayback();
        });
        video.setOnErrorListener((mp, what, extra) -> {
            fail("原片暂时无法播放，请检查网络与视频格式。");
            return true;
        });
        video.setOnCompletionListener(mp -> finishClip());
        video.setOnPreparedListener(mp -> {
            if (!dialog.isShowing()) return;
            if (mp.getDuration() > 0 && start >= mp.getDuration()) {
                fail("起始时间超过片长，请核对教程版本。");
                return;
            }
            mp.setOnSeekCompleteListener(source -> {
                if (dialog.isShowing()) play();
            });
            control.setOnClickListener(v -> {
                if (finished) seek(mp);
                else if (video.isPlaying()) {
                    video.pause();
                    video.removeCallbacks(tick);
                    control.setText("继续播放");
                } else play();
            });
            if (start == 0) play();
            else seek(mp);
        });
    }

    private void fail(String message) {
        video.removeCallbacks(tick);
        position.setText(message);
        control.setEnabled(false);
        control.setText("播放失败");
    }

    private void seek(MediaPlayer mp) {
        control.setEnabled(false);
        control.setText("定位中…");
        mp.seekTo(start, MediaPlayer.SEEK_CLOSEST);
    }

    private void play() {
        finished = false;
        control.setEnabled(true);
        control.setText("暂停");
        video.start();
        video.removeCallbacks(tick);
        video.post(tick);
    }

    private void finishClip() {
        video.removeCallbacks(tick);
        if (video.isPlaying()) video.pause();
        finished = true;
        position.setText(MainActivity.time(start) + " – " + MainActivity.time(end) + "  ·  片段结束");
        control.setText("重播片段");
    }

    private final Runnable tick = new Runnable() {
        @Override public void run() {
            if (!dialog.isShowing() || finished) return;
            int now = video.getCurrentPosition();
            if (now >= end) {
                finishClip();
                return;
            }
            position.setText(MainActivity.time(now) + "  /  " + MainActivity.time(end));
            video.postDelayed(this, 40);
        }
    };

    void show() {
        dialog.show();
        video.setVideoURI(Uri.parse(url));
    }

    void dismiss() { dialog.dismiss(); }
}
