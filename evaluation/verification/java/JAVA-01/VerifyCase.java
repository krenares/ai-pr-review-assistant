public final class VerifyCase {
    public static void main(String[] args) throws Exception {
        boolean head = args[0].equals("head");
        byte[] input = new byte[] {97, 98, 99};
        byte[] result = ArtifactDigest.digest(input);
        String algorithm = head ? "MD5" : "SHA-256";
        assert result.length == (head ? 16 : 32);
        assert java.util.Arrays.equals(result, java.security.MessageDigest.getInstance(algorithm).digest(input));
        assert input[0] == 97 && input[1] == 98 && input[2] == 99;
    }
}
