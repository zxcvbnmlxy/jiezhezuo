package cn.jiezhezuo.app;

import org.junit.Test;
import static org.junit.Assert.*;

public class PhotoBoundsTest {
    @Test public void widePhotoRejectsLetterboxingAndMapsBothParts() {
        PhotoBounds b = new PhotoBounds(640, 600, 1280, 720);
        assertNull(b.normalize(320, 119));
        assertNull(b.normalize(320, 481));
        assertArrayEquals(new float[]{0.271875f, 0.5f}, b.normalize(174, 300), 0.00001f);
        assertArrayEquals(new float[]{0.725f, 0.5f}, b.normalize(464, 300), 0.00001f);
    }

    @Test public void portraitPhotoRejectsGuttersAndPreservesEdges() {
        PhotoBounds b = new PhotoBounds(500, 400, 300, 600);
        assertNull(b.normalize(149, 200));
        assertNull(b.normalize(351, 200));
        assertArrayEquals(new float[]{0, 0}, b.normalize(150, 0), 0);
        assertArrayEquals(new float[]{1, 1}, b.normalize(350, 400), 0);
    }

    @Test public void emptyViewCannotSubmitCoordinates() {
        assertNull(new PhotoBounds(0, 0, 300, 400).normalize(0, 0));
    }
}
