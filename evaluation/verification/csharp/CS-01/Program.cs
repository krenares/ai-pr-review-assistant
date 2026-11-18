using System;
using System.IO;
public static class Program {
    static void Require(bool value) { if (!value) throw new Exception("Fixture assertion failed."); }
    static bool Rejected(string root, string name) {
        try { DownloadPath.Resolve(root, name); return false; }
        catch (ArgumentException) { return true; }
    }
    public static void Main(string[] args) {
        bool head = args[0] == "head";
        // Pure string computations; this directory is never created/accessed.
        string root = Path.Combine(Environment.CurrentDirectory, "synthetic-root");
        Require(DownloadPath.Resolve(root, "report.txt") == Path.Combine(root, "report.txt"));
        string absolute = Path.Combine(Path.GetDirectoryName(root), "outside.txt");
        foreach (string name in new string[] {"../outside.txt", absolute}) {
            if (!head) Require(Rejected(root, name));
            else {
                string normalized = Path.GetFullPath(DownloadPath.Resolve(root, name));
                Require(!normalized.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.Ordinal));
            }
        }
        if (Path.DirectorySeparatorChar == '\\') {
            if (!head) Require(Rejected(root, "..\\outside.txt"));
            else Require(!Path.GetFullPath(DownloadPath.Resolve(root, "..\\outside.txt")).StartsWith(root + Path.DirectorySeparatorChar, StringComparison.Ordinal));
        }
        if (!head) foreach (string name in new string[] {null, "", ".", "..", "folder/file"}) Require(Rejected(root, name));
    }
}
