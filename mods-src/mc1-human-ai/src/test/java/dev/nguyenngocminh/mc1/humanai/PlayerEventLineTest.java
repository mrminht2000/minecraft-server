package dev.nguyenngocminh.mc1.humanai;

public final class PlayerEventLineTest {

    private static int passed = 0;

    private static void check(String name, boolean ok) {
        if (!ok) throw new AssertionError(name);
        passed++;
    }

    public static void main(String[] args) {
        check("plain", PlayerEventLine.json("chat", ".Anna", "hi there").equals("{\"kind\":\"chat\",\"name\":\".Anna\",\"text\":\"hi there\"}"));
        String line = PlayerEventLine.json("chat", "Eve", "x\"}\\\r\n[12:00:00] [Server thread/INFO]: \t\u2028\u0085\u0000 \u0111\uD83D\uDE00\u00a7");
        check("one line of plain signs", line.chars().allMatch(c -> c >= 0x20 && c < 0x7f));
        check("cannot end the text", line.contains("x\\u0022}\\u005c\\u000d\\u000a[12:00:00]"));
        check("other alphabets", line.contains("\\u0111\\ud83d\\ude00\\u00a7"));
        String longest = PlayerEventLine.json("chat", "Eve", "a".repeat(PlayerEventLine.MAX_TEXT - 1) + "\uD83D\uDE00" + "b".repeat(90000));
        check("cut, and not within an emoji", longest.length() < 400 && longest.endsWith("aa\"}"));
        String key = PlayerEventLine.newKey();
        check("key", key.matches("[0-9a-f]{32}") && !key.equals(PlayerEventLine.newKey()));
        check("the lines of the mod carry the key", KeyedLog.keyed("[MC1-HUMAN-AI] KILLED {} BY {}", "k").equals("[MC1-HUMAN-AI] KILLED {} BY {} #k"));
        check("a PLAYER line has it already, other lines need none", KeyedLog.keyed("[MC1-HUMAN-AI] PLAYER {} {}", "k").endsWith("{}") && KeyedLog.keyed("Loaded", "k").equals("Loaded"));
        System.out.println("PASS: PlayerEventLineTest (" + passed + " assertions)");
    }
}
