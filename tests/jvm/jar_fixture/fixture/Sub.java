package fixture;

public class Sub extends Base {
    public Sub(int start) {
        super(start);
    }

    @Override
    public String greet(String name) {
        return "yo " + name;
    }
}
