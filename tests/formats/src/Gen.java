import java.math.*; import java.nio.ByteBuffer; import java.time.*; import java.util.*;
import org.apache.hadoop.conf.Configuration;
import org.apache.iceberg.*; import org.apache.iceberg.data.*; import org.apache.iceberg.data.Record; import org.apache.iceberg.deletes.*;
import org.apache.iceberg.encryption.*; import org.apache.iceberg.hadoop.*; import org.apache.iceberg.io.*;
import org.apache.iceberg.types.*; import static org.apache.iceberg.types.Types.NestedField.*;

/** Writes the same rows as Iceberg tables with Parquet, ORC and Avro files. Arguments: directory, rows per file, and maybe the kinds to write, and 'only' to write just the first table of each. */
public class Gen {
  /** s3://bucket/key as the local file $S3ROOT/bucket/key, which a simulated store then serves. */
  public static class Files extends org.apache.hadoop.fs.RawLocalFileSystem {
    java.net.URI u; public void initialize(java.net.URI uri, Configuration c) throws java.io.IOException { u = java.net.URI.create("s3://" + uri.getHost()); super.initialize(uri, c); setWriteChecksum(false); }
    public java.net.URI getUri() { return u == null ? java.net.URI.create("s3://x") : u; } public String getScheme() { return "s3"; }
    public java.io.File pathToFile(org.apache.hadoop.fs.Path p) { return new java.io.File(System.getenv("S3ROOT") + "/" + u.getHost() + p.toUri().getPath()); }
  }
  static Configuration conf() { Configuration c = new Configuration(); c.set("fs.s3.impl", Files.class.getName()); return c; }
  static Schema schema() {
    return new Schema(
      optional(1, "id", Types.LongType.get()), optional(2, "b", Types.BooleanType.get()), optional(3, "i", Types.IntegerType.get()),
      optional(4, "f", Types.FloatType.get()), optional(5, "d", Types.DoubleType.get()), optional(6, "s", Types.StringType.get()),
      optional(7, "low", Types.StringType.get()), optional(8, "dt", Types.DateType.get()), optional(9, "tm", Types.TimeType.get()),
      optional(10, "ts", Types.TimestampType.withoutZone()), optional(11, "tz", Types.TimestampType.withZone()), optional(12, "u", Types.UUIDType.get()),
      optional(13, "fx", Types.FixedType.ofLength(5)), optional(14, "bin", Types.BinaryType.get()), optional(15, "d9", Types.DecimalType.of(9, 2)),
      optional(16, "d18", Types.DecimalType.of(18, 4)), optional(17, "d38", Types.DecimalType.of(38, 10)),
      optional(18, "st", Types.StructType.of(optional(19, "a", Types.IntegerType.get()), optional(20, "b", Types.StringType.get()),
          optional(21, "inn", Types.StructType.of(optional(22, "x", Types.DoubleType.get()), optional(23, "t", Types.TimestampType.withoutZone()))))),
      optional(24, "li", Types.ListType.ofOptional(25, Types.IntegerType.get())),
      optional(26, "ls", Types.ListType.ofOptional(27, Types.StructType.of(optional(28, "p", Types.StringType.get()), optional(29, "q", Types.LongType.get())))),
      optional(30, "m", Types.MapType.ofOptional(31, 32, Types.StringType.get(), Types.DoubleType.get())),
      optional(33, "mm", Types.MapType.ofOptional(34, 35, Types.IntegerType.get(), Types.ListType.ofOptional(36, Types.StringType.get()))),
      required(37, "seq", Types.IntegerType.get()), optional(38, "grow", Types.IntegerType.get()), optional(39, "nul", Types.StringType.get()),
      optional(40, "one", Types.LongType.get()));
  }
  static String text(Random r, int n) { StringBuilder b = new StringBuilder(); int k = r.nextInt(n + 1); for (int i = 0; i < k; i++) b.append("abcdefgh é漢".charAt(r.nextInt(11))); return b.toString(); }
  static LocalDateTime time(Random r) {
    int k = r.nextInt(10);
    long s = k == 0 ? -(long) (r.nextInt(2000000000)) : k == 1 ? 1420070400L - r.nextInt(100000) : k == 2 ? r.nextInt(5) - 3 : r.nextInt(2000000000);
    int us = r.nextInt(3) == 0 ? 0 : r.nextInt(3) == 0 ? r.nextInt(1000) * 1000 : r.nextInt(1000000);
    // ORC can't tell the last second before 1970 from the first one after: its writer cuts both to second 0.
    if (s == -1 && us >= 1000) s = -2;
    return LocalDateTime.ofEpochSecond(s, us * 1000, ZoneOffset.UTC);
  }
  static BigDecimal dec(Random r, int p, int s) {
    BigInteger v = new BigInteger(r.nextInt(3) == 0 ? 7 : (int) (p * 3.3) - 1, r); if (v.compareTo(BigInteger.TEN.pow(p)) >= 0) v = v.mod(BigInteger.TEN.pow(p));
    return new BigDecimal(r.nextBoolean() ? v.negate() : v, s);
  }
  static final String[] LOW = {"red", "green", "blue", "yellow", "", "very long colour name number six", "é"};
  static Record row(Schema sc, long id, Random r) {
    GenericRecord g = GenericRecord.create(sc);
    Types.NestedField[] f = sc.columns().toArray(new Types.NestedField[0]);
    Object[] v = new Object[f.length];
    v[0] = id; v[1] = r.nextBoolean(); v[2] = r.nextInt(5) == 0 ? r.nextInt() : r.nextInt(100);
    v[3] = r.nextInt(50) == 0 ? Float.NaN : r.nextInt(50) == 0 ? -0.0f : r.nextInt(2000) / 8f - 100; v[4] = r.nextInt(60) == 0 ? Double.NaN : r.nextInt(60) == 0 ? Double.NEGATIVE_INFINITY : r.nextGaussian() * 1000;
    v[5] = text(r, 20); v[6] = LOW[r.nextInt(LOW.length)]; v[7] = LocalDate.ofEpochDay(r.nextInt(40000) - 10000); v[8] = LocalTime.ofNanoOfDay(r.nextLong(86400000000L) * 1000);
    v[9] = time(r); v[10] = time(r).atOffset(ZoneOffset.UTC); v[11] = new UUID(r.nextLong(), r.nextLong());
    byte[] fx = new byte[5]; r.nextBytes(fx); v[12] = fx; byte[] bin = new byte[r.nextInt(9)]; r.nextBytes(bin); v[13] = ByteBuffer.wrap(bin);
    v[14] = dec(r, 9, 2); v[15] = dec(r, 18, 4); v[16] = dec(r, 38, 10);
    Types.StructType st = f[17].type().asStructType(); GenericRecord a = GenericRecord.create(st);
    if (r.nextInt(4) != 0) a.setField("a", r.nextInt(1000)); if (r.nextInt(4) != 0) a.setField("b", text(r, 6));
    if (r.nextInt(4) != 0) { GenericRecord in = GenericRecord.create(st.field("inn").type().asStructType()); if (r.nextInt(3) != 0) in.setField("x", r.nextInt(100) / 4.0); if (r.nextInt(3) != 0) in.setField("t", time(r)); a.setField("inn", in); }
    v[17] = a;
    List<Object> li = new ArrayList<>(); for (int k = r.nextInt(5); k > 0; k--) li.add(r.nextInt(5) == 0 ? null : r.nextInt(100)); v[18] = li;
    List<Object> ls = new ArrayList<>(); Types.StructType el = f[19].type().asListType().elementType().asStructType();
    for (int k = r.nextInt(4); k > 0; k--) { GenericRecord e = GenericRecord.create(el); if (r.nextInt(4) != 0) e.setField("p", text(r, 5)); if (r.nextInt(4) != 0) e.setField("q", r.nextLong()); ls.add(r.nextInt(6) == 0 ? null : e); } v[19] = ls;
    Map<Object, Object> m = new LinkedHashMap<>(); for (int k = r.nextInt(4); k > 0; k--) m.put("k" + k + text(r, 2), r.nextInt(5) == 0 ? null : r.nextInt(100) / 2.0); v[20] = m;
    Map<Object, Object> mm = new LinkedHashMap<>(); for (int k = r.nextInt(3); k > 0; k--) { List<Object> x = new ArrayList<>(); for (int j = r.nextInt(3); j > 0; j--) x.add(r.nextInt(5) == 0 ? null : text(r, 4)); mm.put(k * 7, r.nextInt(5) == 0 ? null : x); } v[21] = mm;
    v[22] = (int) (id / 100); v[23] = r.nextInt(100000); v[24] = null; v[25] = 42L;
    for (int k = 1; k < v.length; k++) if (k != 22 && k != 25 && r.nextInt(8) == 0) v[k] = null;
    for (int k = 0; k < v.length; k++) g.set(k, v[k]);
    return g;
  }
  static Table make(String dir, Schema s, PartitionSpec p, int version, Map<String, String> props) {
    Map<String, String> all = new HashMap<>(props); all.put("format-version", "" + version);
    return new HadoopTables(conf()).create(s, p, SortOrder.unsorted(), all, dir);
  }
  static int next = 0;
  static OutputFile out(Table t, FileFormat f, String what) { return t.io().newOutputFile(t.location() + "/data/" + what + "-" + (next++) + "." + f.name().toLowerCase()); }
  static Map<String, String> writerProps(FileFormat f, String codec) {
    Map<String, String> m = new HashMap<>();
    if (f == FileFormat.AVRO) m.put("write.avro.compression-codec", codec);
    if (f == FileFormat.ORC) { m.put("write.orc.compression-codec", codec); m.put("write.orc.stripe-size-bytes", "4194304");
      // ORC_PROPS="key=value,key=value" sets more of the writer's properties, such as orc.write.format=0.11.
      for (String p : System.getenv().getOrDefault("ORC_PROPS", "").split(",")) if (p.contains("=")) m.put(p.substring(0, p.indexOf('=')), p.substring(p.indexOf('=') + 1)); }
    if (f == FileFormat.PARQUET) { m.put("write.parquet.compression-codec", codec.equals("zlib") || codec.equals("gzip") || codec.equals("none") || codec.equals("lz4") ? "zstd" : codec); }
    return m;
  }
  static DataFile data(Table t, FileFormat f, String codec, List<Record> rows, StructLike part) throws Exception {
    GenericAppenderFactory af = new GenericAppenderFactory(t.schema(), t.spec()); af.setAll(writerProps(f, codec));
    DataWriter<Record> w = af.newDataWriter(EncryptedFiles.encryptedOutput(out(t, f, "d"), EncryptionKeyMetadata.EMPTY), f, part);
    try (w) { for (Record r : rows) w.write(r); }
    return w.toDataFile();
  }
  static DeleteFile positions(Table t, FileFormat f, Map<String, List<Long>> which, StructLike part) throws Exception {
    GenericAppenderFactory af = new GenericAppenderFactory(t.schema(), t.spec());
    PositionDeleteWriter<Record> w = af.newPosDeleteWriter(EncryptedFiles.encryptedOutput(out(t, f, "p"), EncryptionKeyMetadata.EMPTY), f, part);
    PositionDelete<Record> d = PositionDelete.create();
    try (w) { for (String p : new TreeSet<>(which.keySet())) for (long k : which.get(p)) w.write(d.set(p, k, null)); }
    return w.toDeleteFile();
  }
  static DeleteFile keys(Table t, FileFormat f, String[] cols, List<Record> rows, StructLike part) throws Exception {
    Schema s = t.schema().select(cols); int[] ids = s.columns().stream().mapToInt(Types.NestedField::fieldId).toArray();
    GenericAppenderFactory af = new GenericAppenderFactory(t.schema(), t.spec(), ids, s, null);
    EqualityDeleteWriter<Record> w = af.newEqDeleteWriter(EncryptedFiles.encryptedOutput(out(t, f, "e"), EncryptionKeyMetadata.EMPTY), f, part);
    try (w) { for (Record r : rows) { GenericRecord k = GenericRecord.create(s); for (String c : cols) k.setField(c, r.getField(c)); w.write(k); } }
    return w.toDeleteFile();
  }
  static List<Record> rows(Schema s, long from, int n) { List<Record> l = new ArrayList<>(); for (long i = from; i < from + n; i++) l.add(row(s, i, new Random(i * 7919 + 13))); return l; }

  public static void main(String[] a) throws Exception {
    String dir = a[0]; int n = Integer.parseInt(a[1]);
    Object[][] kinds = {{FileFormat.PARQUET, "zstd", "parquet"}, {FileFormat.AVRO, "gzip", "avro"}, {FileFormat.AVRO, "zstd", "avroz"}, {FileFormat.AVRO, "snappy", "avros"}, {FileFormat.AVRO, "uncompressed", "avrou"},
        {FileFormat.ORC, "zlib", "orc"}, {FileFormat.ORC, "zstd", "orcz"}, {FileFormat.ORC, "snappy", "orcs"}, {FileFormat.ORC, "lz4", "orcl"}, {FileFormat.ORC, "none", "orcn"}};
    for (Object[] k : kinds) {
      FileFormat f = (FileFormat) k[0]; String codec = (String) k[1], name = (String) k[2];
      if (a.length > 2 && !List.of(a[2].split(",")).contains(name)) continue;
      // plain: first format, manifests named in the metadata itself
      Table t = make(dir + "/v1_" + name, schema(), PartitionSpec.unpartitioned(), 1, Map.of("write.manifest-lists.enabled", "false", "write.format.default", f.name().toLowerCase()));
      t.newAppend().appendFile(data(t, f, codec, rows(t.schema(), 0, n), null)).commit();
      t.newAppend().appendFile(data(t, f, codec, rows(t.schema(), n, n / 3), null)).commit();
      if (a.length > 3) continue;
      // deletes of both kinds
      t = make(dir + "/del_" + name, schema(), PartitionSpec.unpartitioned(), 2, Map.of());
      List<Record> r1 = rows(t.schema(), 0, n), r2 = rows(t.schema(), n, n / 3);
      DataFile d1 = data(t, f, codec, r1, null), d2 = data(t, f, codec, r2, null);
      t.newAppend().appendFile(d1).appendFile(d2).commit();
      List<Long> p1 = new ArrayList<>(), p2 = new ArrayList<>(); Random q = new Random(5);
      for (long i = 0; i < n; i++) if (q.nextInt(10) == 0 || (i > n / 2 && i < n / 2 + 300)) p1.add(i); for (long i = 0; i < n / 3; i += 7) p2.add(i);
      t.newRowDelta().addDeletes(positions(t, f, Map.of(d1.location(), p1, d2.location(), p2), null)).commit();
      List<Record> e1 = new ArrayList<>(), e2 = new ArrayList<>(); for (int i = 0; i < r1.size(); i += 11) e1.add(r1.get(i)); for (int i = 3; i < r2.size(); i += 53) e2.add(r2.get(i));
      t.newRowDelta().addDeletes(keys(t, f, new String[]{"id"}, e1, null)).addDeletes(keys(t, f, new String[]{"s", "d38", "ts"}, e2, null)).commit();
      t.newAppend().appendFile(data(t, f, codec, rows(t.schema(), 2L * n, n / 10), null)).commit();
      // partitions
      Schema s0 = schema();
      t = make(dir + "/part_" + name, s0, PartitionSpec.builderFor(s0).identity("low").build(), 2, Map.of());
      Map<String, List<Record>> by = new TreeMap<>(); for (Record r : rows(t.schema(), 0, n)) by.computeIfAbsent("" + r.getField("low"), x -> new ArrayList<>()).add(r);
      AppendFiles ap = t.newAppend();
      for (List<Record> l : by.values()) { GenericRecord p = GenericRecord.create(t.spec().partitionType()); p.set(0, l.get(0).getField("low")); ap.appendFile(data(t, f, codec, l, p)); } ap.commit();
      // evolution
      t = make(dir + "/evo_" + name, schema(), PartitionSpec.unpartitioned(), 2, Map.of());
      t.newAppend().appendFile(data(t, f, codec, rows(t.schema(), 0, n / 2), null)).commit();
      t.updateSchema().renameColumn("s", "words").deleteColumn("b").updateColumn("i", Types.LongType.get()).updateColumn("f", Types.DoubleType.get()).updateColumn("d9", Types.DecimalType.of(20, 2))
        .addColumn("st", "extra", Types.StringType.get()).addColumn("fresh", Types.LongType.get()).renameColumn("st.a", "first").addColumn("ls.element", "z", Types.IntegerType.get()).commit();
      t.newAppend().appendFile(evolved(t, f, codec, n)).commit();
      System.out.println(name);
    }
  }
  static DataFile evolved(Table t, FileFormat f, String codec, int n) throws Exception {
    List<Record> l = new ArrayList<>(); Schema old = schema();
    for (Record r : rows(old, n, n / 4)) {
      GenericRecord g = GenericRecord.create(t.schema());
      for (Types.NestedField c : t.schema().columns()) {
        Object v = null; Types.NestedField o = old.findField(c.name().equals("words") ? "s" : c.name()); if (o != null) v = r.getField(o.name());
        if (v != null && c.name().equals("i")) v = ((Integer) v).longValue() * 3000000000L; if (v != null && c.name().equals("f")) v = ((Float) v).doubleValue() / 3;
        if (c.name().equals("fresh")) v = (Long) r.getField("id") * 2;
        if (v != null && c.name().equals("st")) { GenericRecord x = GenericRecord.create(c.type().asStructType()); Record y = (Record) v; x.setField("first", y.getField("a")); x.setField("b", y.getField("b")); x.setField("inn", y.getField("inn")); x.setField("extra", "e" + r.getField("id")); v = x; }
        if (v != null && c.name().equals("ls")) { List<Object> z = new ArrayList<>(); for (Object e : (List<?>) v) { if (e == null) { z.add(null); continue; } GenericRecord x = GenericRecord.create(c.type().asListType().elementType().asStructType()); x.setField("p", ((Record) e).getField("p")); x.setField("q", ((Record) e).getField("q")); x.setField("z", 5); z.add(x); } v = z; }
        g.setField(c.name(), v);
      }
      l.add(g);
    }
    return data(t, f, codec, l, null);
  }
}
