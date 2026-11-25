package fix;

public class FixException extends Exception {
    public final int code;

    public FixException(int code) {
        super("fixture failure " + code);
        this.code = code;
    }
}
