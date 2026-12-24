package cn.jiezhezuo.app;

import org.junit.Test;
import java.util.Arrays;
import java.util.List;
import java.util.Collections;
import static org.junit.Assert.*;

public class PartCodesTest {
    private final List<String> catalog = Arrays.asList("示例-001/A", "001", "001-A", "001-a", "D 20.1", "外壳/09");

    @Test public void matchesWholeNumberOrLabelField() {
        assertEquals(Collections.singleton("示例-001/A"),
                PartCodes.readLabel("内轴 20 mm\n厂家编号： 示例-001/A \r\n示例-001/A", catalog));
        assertEquals(Collections.singleton("D 20.1"), PartCodes.readLabel("part no.: D 20.1", catalog));
    }

    @Test public void preservesCasePunctuationAndLeadingZeros() {
        assertEquals(Collections.singleton("001-a"), PartCodes.readLabel("P/N:001-a", catalog));
        assertTrue(PartCodes.readLabel("1-A\n001/A\nOO1-A\nD20.1\n001-A-3", catalog).isEmpty());
    }

    @Test public void rejectsPartialAndUnrelatedNumbers() {
        assertTrue(PartCodes.readLabel("供应商电话 001\n尺寸：001\nZ001\n001-A 001-a\n", catalog).isEmpty());
    }

    @Test public void repeatedCodeCountsOnceButDifferentPartsRemainAmbiguous() {
        assertEquals(2, PartCodes.readLabel("编号 001-A\n001-A\n外壳/09", catalog).size());
        assertEquals(2, PartCodes.readLabel("P/N:001", Arrays.asList("P/N:001", "001")).size());
    }
}
