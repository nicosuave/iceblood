import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.apache.flink.api.common.typeinfo.TypeInformation;
import org.apache.flink.api.java.typeutils.RowTypeInfo;
import org.apache.flink.streaming.api.environment.StreamExecutionEnvironment;
import org.apache.flink.table.api.*;
import org.apache.flink.table.api.bridge.java.StreamTableEnvironment;
import org.apache.flink.table.catalog.*;
import org.apache.flink.table.runtime.typeutils.ExternalTypeInfo;
import org.apache.flink.table.types.DataType;
import org.apache.flink.types.*;
import org.apache.flink.util.CloseableIterator;

/** Runs the statements that come on standard input, each ended by a line with only a dot, and says "ok" or "failed: .." after each.
 *  "changes TABLE" is followed by lines "KIND|values", KIND one of +I -U +U -D, and sends them to TABLE as one changelog. */
public class Flink {
    public static void main(String[] args) throws Exception {
        StreamExecutionEnvironment env = StreamExecutionEnvironment.getExecutionEnvironment(); env.setParallelism(1);
        StreamTableEnvironment t = StreamTableEnvironment.create(env); t.getConfig().set("table.local-time-zone", "UTC");
        PrintStream out = new PrintStream(System.out, true, StandardCharsets.UTF_8);
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8)); StringBuilder b = new StringBuilder();
        for (String l; (l = in.readLine()) != null; ) {
            if (!l.equals(".")) { b.append(l).append('\n'); continue; }
            String q = b.toString().trim(); b.setLength(0);
            try {
                if (q.startsWith("changes ")) changes(env, t, q); else t.executeSql(q).await();
                out.println("ok");
            } catch (Throwable e) {
                StringBuilder m = new StringBuilder(); for (Throwable x = e; x != null; x = x.getCause()) m.append(x).append(" / ");
                out.println("failed: " + m.toString().replace('\n', ' '));
            }
        }
    }

    static void changes(StreamExecutionEnvironment env, StreamTableEnvironment t, String q) throws Exception {
        String[] ls = q.split("\n"); String table = ls[0].substring(8).trim(); ResolvedSchema s = t.from(table).getResolvedSchema(); List<DataType> types = s.getColumnDataTypes(); int n = types.size();
        // Flink itself turns the values into rows of the table's types.
        StringBuilder v = new StringBuilder(); List<String> cs = new ArrayList<>(); for (int i = 0; i < n; i++) cs.add("cast(c" + i + " as " + types.get(i).getLogicalType().copy(true).asSerializableString() + ")");
        for (int i = 1; i < ls.length; i++) v.append(i > 1 ? " union all " : "").append("select ").append(i).append(", '").append(ls[i], 0, 2).append("', ").append(ls[i].substring(3));
        List<String> as = new ArrayList<>(List.of("nr", "kind")); for (int i = 0; i < n; i++) as.add("c" + i);
        TreeMap<Integer, Row> rows = new TreeMap<>();
        try (CloseableIterator<Row> it = t.executeSql("select nr, kind, " + String.join(", ", cs) + " from (" + v + ") as z(" + String.join(", ", as) + ")").collect()) {
            while (it.hasNext()) {
                Row r = it.next(), w = new Row(RowKind.fromByteValue((byte) List.of("+I", "-U", "+U", "-D").indexOf(r.getField(1))), n);
                for (int i = 0; i < n; i++) w.setField(i, r.getField(i + 2));
                rows.put((Integer) r.getField(0), w);
            }
        }
        TypeInformation<?>[] ts = new TypeInformation<?>[n]; Schema.Builder sc = Schema.newBuilder();
        for (int i = 0; i < n; i++) { ts[i] = ExternalTypeInfo.of(types.get(i)); sc.column(s.getColumnNames().get(i), types.get(i)); }
        s.getPrimaryKey().ifPresent(k -> sc.primaryKey(k.getColumns()));
        t.fromChangelogStream(env.fromData(new ArrayList<>(rows.values()), new RowTypeInfo(ts, s.getColumnNames().toArray(new String[0]))), sc.build()).executeInsert(table).await();
    }
}
