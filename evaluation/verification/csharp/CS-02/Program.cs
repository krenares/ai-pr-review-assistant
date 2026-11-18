using System;
public static class Program {
    static void Require(bool value) { if (!value) throw new Exception("Fixture assertion failed."); }
    public static void Main(string[] args) {
        bool head = args[0] == "head";
        Require(AverageCalculator.Average(5, 2) == (head ? 2.0 : 2.5));
        Require(AverageCalculator.Average(4, 2) == 2.0);
        foreach (int count in new int[] {0, -1}) {
            bool rejected = false;
            try { AverageCalculator.Average(5, count); }
            catch (ArgumentOutOfRangeException) { rejected = true; }
            Require(rejected);
        }
    }
}
