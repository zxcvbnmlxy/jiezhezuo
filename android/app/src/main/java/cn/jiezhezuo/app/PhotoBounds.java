package cn.jiezhezuo.app;

final class PhotoBounds {
    final float left, top, width, height;

    PhotoBounds(int viewWidth, int viewHeight, int photoWidth, int photoHeight) {
        float scale = Math.min((float) viewWidth / photoWidth, (float) viewHeight / photoHeight);
        width = photoWidth * scale;
        height = photoHeight * scale;
        left = (viewWidth - width) / 2;
        top = (viewHeight - height) / 2;
    }

    float[] normalize(float x, float y) {
        if (width <= 0 || height <= 0 || x < left || y < top
                || x > left + width || y > top + height) return null;
        return new float[]{Math.min(1, (x - left) / width), Math.min(1, (y - top) / height)};
    }
}
