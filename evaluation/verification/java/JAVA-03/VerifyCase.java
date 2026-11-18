public final class VerifyCase {
    public static void main(String[] args) {
        for (int width = 0; width <= 1000; width += 10) {
            for (int height = 0; height <= 1000; height += 10) {
                assert Rectangle.perimeter(width, height) == 2 * (width + height);
            }
        }
        assert Rectangle.perimeter(2, 3) == 10;
    }
}
