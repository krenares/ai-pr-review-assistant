public final class VerifyCase {
    public static void main(String[] args) {
        int[] boundaries = {Integer.MIN_VALUE, -1, 0, 1, Integer.MAX_VALUE};
        for (int w : boundaries) assert Shipping.fee(w) == (w < 0 ? -1 : w == 0 ? 0 : 5);
        for (int w = -1000; w <= 1000; w++) {
            assert Shipping.fee(w) == (w < 0 ? -1 : w == 0 ? 0 : 5);
            assert Shipping.fee(w) != -2;
        }
    }
}
