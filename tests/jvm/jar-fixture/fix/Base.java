package fix;

public class Base implements Greeter {
    public static int TOTAL = 7;
    public static final String NAME = "base";
    public int count;
    private int hidden;

    public Base(int start) {
        count = start;
        hidden = start;
    }

    public int add(int n) {
        count += n;
        return count;
    }

    public int add(int a, int b) {
        count += a * b;
        return count;
    }

    public static int twice(int n) {
        return 2 * n;
    }

    public static Base make(int start) {
        return new Sub(start);
    }

    public String greet(String name) {
        return "hi " + name;
    }

    public void fail(int code) throws FixException {
        throw new FixException(code + hidden);
    }

    protected int protectedTwice() {
        return count * 2;
    }

    int packageOnly() {
        return 0;
    }

    private int secret() {
        return hidden;
    }
}
