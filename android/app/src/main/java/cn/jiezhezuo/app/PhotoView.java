package cn.jiezhezuo.app;

import android.content.Context;
import android.graphics.*;
import android.util.AttributeSet;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;

public final class PhotoView extends View {
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
    private final float density = getResources().getDisplayMetrics().density;
    private Bitmap bitmap;
    private float[] point;
    private float downX, downY;
    private Runnable onSelect;

    public PhotoView(Context context, AttributeSet attrs) {
        super(context, attrs);
        setClickable(true);
        setFocusable(true);
    }

    void setPhoto(Bitmap photo) {
        bitmap = photo;
        point = null;
        invalidate();
    }

    Bitmap photo() { return bitmap; }
    float[] selection() { return point; }
    void onSelection(Runnable action) { onSelect = action; }

    private PhotoBounds bounds() {
        return new PhotoBounds(getWidth(), getHeight(), bitmap.getWidth(), bitmap.getHeight());
    }

    @Override protected void onDraw(Canvas canvas) {
        if (bitmap == null) return;
        PhotoBounds area = bounds();
        canvas.drawBitmap(bitmap, null, new RectF(area.left, area.top,
                area.left + area.width, area.top + area.height), paint);
        if (point == null) return;
        float x = area.left + point[0] * area.width;
        float y = area.top + point[1] * area.height;
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(5 * density);
        paint.setColor(0xAA00372C);
        canvas.drawCircle(x, y, 16 * density, paint);
        paint.setStrokeWidth(2 * density);
        paint.setColor(Color.WHITE);
        canvas.drawCircle(x, y, 16 * density, paint);
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(0xFFCCF894);
        canvas.drawCircle(x, y, 5 * density, paint);
    }

    @Override public boolean onTouchEvent(MotionEvent event) {
        if (bitmap == null || !isEnabled()) return false;
        switch (event.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                downX = event.getX();
                downY = event.getY();
                return bounds().normalize(downX, downY) != null;
            case MotionEvent.ACTION_UP:
                if (Math.hypot(event.getX() - downX, event.getY() - downY)
                        > ViewConfiguration.get(getContext()).getScaledTouchSlop()) return true;
                float[] selected = bounds().normalize(event.getX(), event.getY());
                if (selected != null) {
                    point = selected;
                    performClick();
                }
                break;
        }
        return true;
    }

    @Override public boolean performClick() {
        super.performClick();
        if (bitmap == null || !isEnabled()) return false;
        if (point == null) point = new float[]{0.5f, 0.5f};
        invalidate();
        if (onSelect != null) onSelect.run();
        return true;
    }
}
