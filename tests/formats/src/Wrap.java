// Makes Iceberg tables around ORC files that others wrote, and the same rows in Parquet, without field ids.
// Usage: Wrap OUT_DIR, with "name orc_file parquet_file rows" on each line of standard input.
import java.io.*; import java.util.*;
import org.apache.hadoop.conf.Configuration; import org.apache.hadoop.fs.Path;
import org.apache.iceberg.*; import org.apache.iceberg.hadoop.HadoopTables; import org.apache.iceberg.mapping.*; import org.apache.iceberg.types.*;
import org.apache.orc.*;
public class Wrap {
  static int id = 0;
  static Type type(TypeDescription t) {
    switch (t.getCategory()) {
      case BOOLEAN: return Types.BooleanType.get();
      case BYTE: case SHORT: case INT: return Types.IntegerType.get();
      case LONG: return Types.LongType.get();
      case FLOAT: return Types.FloatType.get();
      case DOUBLE: return Types.DoubleType.get();
      case STRING: case VARCHAR: case CHAR: return Types.StringType.get();
      case BINARY: return Types.BinaryType.get();
      case DATE: return Types.DateType.get();
      case TIMESTAMP: return Types.TimestampType.withoutZone();
      case TIMESTAMP_INSTANT: return Types.TimestampType.withZone();
      case DECIMAL: return Types.DecimalType.of(t.getPrecision(), t.getScale());
      case LIST: { int e = ++id; return Types.ListType.ofOptional(e, type(t.getChildren().get(0))); }
      case MAP: { int k = ++id, v = ++id; return Types.MapType.ofOptional(k, v, type(t.getChildren().get(0)), type(t.getChildren().get(1))); }
      case STRUCT: return Types.StructType.of(fields(t));
      default: throw new RuntimeException("no type for " + t);
    }
  }
  static List<Types.NestedField> fields(TypeDescription t) {
    List<Types.NestedField> l = new ArrayList<>();
    for (int i = 0; i < t.getChildren().size(); i++) { int n = ++id; l.add(Types.NestedField.optional(n, t.getFieldNames().get(i), type(t.getChildren().get(i)))); }
    return l;
  }
  public static void main(String[] a) throws Exception {
    Configuration c = new Configuration();
    BufferedReader in = new BufferedReader(new InputStreamReader(System.in));
    for (String l; (l = in.readLine()) != null; ) {
      String[] p = l.split(" ");
      try {
        id = 0;
        Schema s; try (org.apache.orc.Reader r = OrcFile.createReader(new Path(p[1]), OrcFile.readerOptions(c))) { s = new Schema(fields(r.getSchema())); }
        for (int k = 1; k < 3; k++) {
          FileFormat f = k == 1 ? FileFormat.ORC : FileFormat.PARQUET;
          Table t = new HadoopTables(c).create(s, PartitionSpec.unpartitioned(), Map.of("format-version", "2"), a[0] + "/" + p[0] + (k == 1 ? "_orc" : "_parquet"));
          t.updateProperties().set(TableProperties.DEFAULT_NAME_MAPPING, NameMappingParser.toJson(MappingUtil.create(t.schema()))).commit();
          t.newAppend().appendFile(DataFiles.builder(t.spec()).withPath(p[k]).withFormat(f).withFileSizeInBytes(new File(p[k]).length()).withRecordCount(Long.parseLong(p[3])).build()).commit();
        }
        System.out.println(p[0]);
      } catch (Throwable e) { System.err.println("SKIP " + p[0] + " " + e.toString().split("\n")[0]); }
    }
  }
}
