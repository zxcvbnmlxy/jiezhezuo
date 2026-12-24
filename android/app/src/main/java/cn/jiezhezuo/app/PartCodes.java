package cn.jiezhezuo.app;

import java.util.Collection;
import java.util.LinkedHashSet;
import java.util.Set;
import java.util.regex.Pattern;

/** Only complete, case-sensitive part numbers are evidence. Preserve internal punctuation. */
final class PartCodes {
    private static final Pattern FIELD = Pattern.compile(
            "^(?:厂家编号|零件编号|零件号|物料编码|料号|编号|P/N|Part No\\.?|Part Number)(?:\\s*[:：]\\s*|\\s+)",
            Pattern.CASE_INSENSITIVE);

    private PartCodes() {}

    static Set<String> readLabel(String text, Collection<String> catalog) {
        Set<String> hits = new LinkedHashSet<>();
        for (String line : text.split("[\\r\\n]+")) {
            String value = line.trim();
            if (catalog.contains(value)) hits.add(value);
            String number = FIELD.matcher(value).replaceFirst("");
            if (catalog.contains(number)) hits.add(number);
        }
        return hits;
    }
}
