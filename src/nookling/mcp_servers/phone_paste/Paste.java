// Puts text on the device's clipboard, so she can paste what `adb shell input text` can't type, such as Chinese.
// Run by adb's shell with app_process. Everything goes through reflection: these are hidden APIs, and their arguments
// differ between Android versions. Build: see phone.md.

import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

public class Paste {
    public static void main(String[] args) throws Exception {
        String text = new String(Base64.getDecoder().decode(args[0]), StandardCharsets.UTF_8);
        Class<?> binder = Class.forName("android.os.IBinder");
        Object service = Class.forName("android.os.ServiceManager")
                .getMethod("getService", String.class).invoke(null, "clipboard");
        Object clipboard = Class.forName("android.content.IClipboard$Stub")
                .getMethod("asInterface", binder).invoke(null, service);
        Class<?> clipData = Class.forName("android.content.ClipData");
        Object clip = clipData.getMethod("newPlainText", CharSequence.class, CharSequence.class)
                .invoke(null, "nookling", text);
        for (Method method : clipboard.getClass().getMethods()) {
            if (!method.getName().equals("setPrimaryClip")) {
                continue;
            }
            Class<?>[] types = method.getParameterTypes();
            Object[] values = new Object[types.length];
            boolean named = false;
            for (int i = 0; i < types.length; i++) {
                if (types[i] == clipData) {
                    values[i] = clip;
                } else if (types[i] == String.class) {
                    values[i] = named ? null : "com.android.shell"; // the package, then an attribution tag if any
                    named = true;
                } else if (types[i] == int.class) {
                    values[i] = 0; // user 0, device 0
                }
            }
            method.invoke(clipboard, values);
            System.out.println("ok");
            return;
        }
        throw new IllegalStateException("no setPrimaryClip here");
    }
}
