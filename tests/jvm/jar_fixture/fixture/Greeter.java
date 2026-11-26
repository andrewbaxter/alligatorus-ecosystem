package fixture;

public interface Greeter {
    public static final int VERSION = 3;

    String greet(String name);

    public static Greeter of(String prefix) {
        return name -> prefix + name;
    }
}
