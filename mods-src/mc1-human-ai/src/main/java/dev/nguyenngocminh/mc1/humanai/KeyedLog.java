package dev.nguyenngocminh.mc1.humanai;

import org.slf4j.Logger;

import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Proxy;

/**
 * The log of the mod. Each line the director may act on ends with the key of this run (see PlayerEvents.KEY), so that a line
 * which came into the log by a line break in somebody else's text pays nobody and ends no contract.
 */
public final class KeyedLog {

    static final String MARK = "[MC1-HUMAN-AI] ";

    private KeyedLog() {
    }

    /** The first text of a message; the arguments of a format come later and are never looked at. */
    static String keyed(String text, String key) {
        return text.startsWith(MARK) && !text.startsWith(MARK + "PLAYER ") ? text + " #" + key : text;
    }

    static Logger wrap(Logger log, String key) {
        return (Logger) Proxy.newProxyInstance(KeyedLog.class.getClassLoader(), new Class<?>[]{Logger.class}, (self, method, args) -> {
            if (args != null && args.length > 0 && args[0] instanceof String text && method.getName().equals("info")) args[0] = keyed(text, key);
            try {
                return method.invoke(log, args);
            } catch (InvocationTargetException ex) {
                throw ex.getCause();
            }
        });
    }
}
