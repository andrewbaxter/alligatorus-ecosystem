package fixture;

public class Base implements Greeter {
    public static int TOTAL = 7;
    public static final String NAME = "base";
    public int count;
    private int hidden;

    public Base(int start) {
        count = start;
        hidden = start;
    }

    public int add(int amount) {
        count += amount;
        return count;
    }

    public int add(int first, int second) {
        count += first * second;
        return count;
    }

    public static int twice(int value) {
        return 2 * value;
    }

    public static Base make(int start) {
        return new Sub(start);
    }

    public String greet(String name) {
        return "hi " + name;
    }

    public void fail(int code) throws FixtureException {
        throw new FixtureException(code + hidden);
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
