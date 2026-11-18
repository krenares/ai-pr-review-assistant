using System;
public static class Program {
    public static void Main(string[] args) {
        for (int w = 0; w <= 1000; w++) {
            for (int h = 0; h <= 1000; h++) {
                if (AreaCalculator.Area(w, h) != w * h) throw new Exception("Fixture assertion failed.");
            }
        }
        if (AreaCalculator.Area(3, 4) != 12) throw new Exception("Fixture assertion failed.");
    }
}
