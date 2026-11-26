package fixture;

public class FixtureException extends Exception {
    public final int code;

    public FixtureException(int code) {
        super("fixture failure " + code);
        this.code = code;
    }
}
