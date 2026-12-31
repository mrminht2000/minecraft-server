package dev.nguyenngocminh.mc1.humanai;

import java.security.SecureRandom;
import java.util.HexFormat;

/** The text of a PLAYER line in the log (no Minecraft classes). Everything a player can choose is inside JSON in plain ASCII. */
public final class PlayerEventLine {

    static final int MAX_TEXT = 256;   // what the game itself allows in one chat line

    private PlayerEventLine() {
    }

    public static String newKey() {
        byte[] raw = new byte[16];
        new SecureRandom().nextBytes(raw);
        return HexFormat.of().formatHex(raw);
    }

    public static String json(String kind, String name, String text) {
        return "{\"kind\":" + quote(kind) + ",\"name\":" + quote(name) + ",\"text\":" + quote(text) + "}";
    }

    /** No line break, control character or sign of another alphabet gets into the log as itself, whatever its encoding is. */
    private static String quote(String s) {
        int end = Math.min(s.length(), MAX_TEXT);
        if (end < s.length() && Character.isHighSurrogate(s.charAt(end - 1))) end--;   // never half an emoji
        StringBuilder out = new StringBuilder("\"");
        for (int i = 0; i < end; i++) {
            char c = s.charAt(i);
            if (c >= 0x20 && c < 0x7f && c != '"' && c != '\\') out.append(c);
            else out.append(String.format("\\u%04x", (int) c));
        }
        return out.append('"').toString();
    }
}
