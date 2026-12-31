// Lucene's side of ../lucene.py: builds an index of texts read from standard input, and times rankings over it.
//   Bench build DIR THREADS          reads (id: i64, bytes: i32, UTF-8)* in big-endian order; -1 bytes is NULL
//   Bench merge DIR                  joins all segments into one
//   Bench run DIR THREADS TOPS RUNS WARMUP whole|split    reads one query a line; prints JSON lines
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicReference;
import org.apache.lucene.analysis.*;
import org.apache.lucene.analysis.tokenattributes.*;
import org.apache.lucene.document.*;
import org.apache.lucene.index.*;
import org.apache.lucene.search.*;
import org.apache.lucene.search.similarities.BM25Similarity;
import org.apache.lucene.store.*;

public class Bench {
    /** iceblood's words (pkg/fts/words.blood, and ref.py beside this directory): lower-cased runs of Unicode letters and digits, Han and hiragana
        a word each, katakana apart from other letters. */
    static final class Words extends Tokenizer {
        private final CharTermAttribute term = addAttribute(CharTermAttribute.class);
        private final PositionIncrementAttribute step = addAttribute(PositionIncrementAttribute.class);
        private final char[] buffer = new char[8192];
        private int at, end, held = -2;

        private int unit() throws IOException {
            if (at == end) { end = input.read(buffer, 0, buffer.length); at = 0; if (end <= 0) { end = 0; return -1; } }
            return buffer[at++];
        }
        private int next() throws IOException {
            if (held != -2) { int c = held; held = -2; return c; }
            int a = unit();
            if (a < 0 || !Character.isHighSurrogate((char) a)) return a;
            int b = unit();
            return b >= 0 && Character.isLowSurrogate((char) b) ? Character.toCodePoint((char) a, (char) b) : a;
        }
        static boolean alone(int c) { return c >= 0x3041 && c <= 0x309f || c >= 0x3400 && c <= 0x4dbf || c >= 0x4e00 && c <= 0x9fff || c >= 0xf900 && c <= 0xfaff || c >= 0x20000 && c <= 0x3ffff; }
        static boolean kana(int c) { return c >= 0x30a1 && c <= 0x30ff || c >= 0x31f0 && c <= 0x31ff || c >= 0xff66 && c <= 0xff9f; }
        static boolean part(int c) {
            if (c < 128) return c >= '0' && c <= '9' || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z';
            int t = Character.getType(c);
            return Character.isAlphabetic(c) || t == Character.DECIMAL_DIGIT_NUMBER || t == Character.LETTER_NUMBER || t == Character.OTHER_NUMBER || c >= 0x300 && c <= 0x36f;
        }
        @Override public boolean incrementToken() throws IOException {
            clearAttributes(); step.setPositionIncrement(1);
            boolean any = false, ofKana = false;
            char[] pair = new char[2];
            while (true) {
                int c = next();
                if (c < 0) return any;
                if (alone(c)) {
                    if (any) { held = c; return true; }
                    term.append(new String(Character.toChars(c))); return true;
                }
                if (!part(c)) { if (any) return true; continue; }
                if (any && kana(c) != ofKana) { held = c; return true; }
                if (!any) { any = true; ofKana = kana(c); }
                // A longer word counts as one, but only its start is kept: Lucene refuses terms over 32,766 bytes.
                if (term.length() < 1000) { int n = Character.toChars(Character.toLowerCase(c), pair, 0); term.append(pair[0]); if (n == 2) term.append(pair[1]); }
            }
        }
        @Override public void reset() throws IOException { super.reset(); at = end = 0; held = -2; }
    }
    static final Analyzer ANALYZER = new Analyzer() {
        @Override protected TokenStreamComponents createComponents(String field) { return new TokenStreamComponents(new Words()); }
    };
    static IndexWriterConfig config() { return new IndexWriterConfig(ANALYZER).setSimilarity(new BM25Similarity(1.2f, 0.75f)).setRAMBufferSizeMB(1024); }

    record Text(long id, String text) {}

    static void build(Path dir, int threads) throws Exception {
        // As iceblood's index and Tantivy's: rows, counts, lengths and positions. The id is a column, the text isn't stored.
        FieldType type = new FieldType(); type.setIndexOptions(IndexOptions.DOCS_AND_FREQS_AND_POSITIONS); type.setTokenized(true); type.freeze();
        BlockingQueue<List<Text>> queue = new ArrayBlockingQueue<>(threads * 2);
        AtomicReference<Throwable> failed = new AtomicReference<>();
        try (Directory d = FSDirectory.open(dir); IndexWriter w = new IndexWriter(d, config())) {
            List<Thread> workers = new ArrayList<>();
            for (int i = 0; i < threads; i++) {
                Thread t = new Thread(() -> {
                    try {
                        for (List<Text> some = queue.take(); !some.isEmpty(); some = queue.take())
                            for (Text x : some) {
                                Document doc = new Document(); doc.add(new NumericDocValuesField("id", x.id));
                                if (x.text != null) doc.add(new Field("text", x.text, type));
                                w.addDocument(doc);
                            }
                    } catch (Throwable e) { failed.set(e); }
                });
                t.start(); workers.add(t);
            }
            DataInputStream in = new DataInputStream(new BufferedInputStream(System.in, 1 << 20));
            List<Text> some = new ArrayList<>();
            while (failed.get() == null) {
                long id;
                try { id = in.readLong(); } catch (EOFException e) { break; }
                int n = in.readInt(); some.add(new Text(id, n < 0 ? null : new String(in.readNBytes(n), StandardCharsets.UTF_8)));
                if (some.size() == 1000) { while (!queue.offer(some, 1, TimeUnit.SECONDS)) if (failed.get() != null) break; some = new ArrayList<>(); }
            }
            if (failed.get() == null) { if (!some.isEmpty()) queue.put(some); for (Thread t : workers) queue.put(List.of()); for (Thread t : workers) t.join(); }
            if (failed.get() != null) { failed.get().printStackTrace(); System.exit(1); }
            w.commit();
        }
        // Closing waits for the merges that the default policy started.
    }

    static Query parse(String text) throws IOException {
        BooleanQuery.Builder b = new BooleanQuery.Builder();
        try (TokenStream s = ANALYZER.tokenStream("text", text)) {
            CharTermAttribute t = s.getAttribute(CharTermAttribute.class); s.reset();
            while (s.incrementToken()) b.add(new TermQuery(new Term("text", t.toString())), BooleanClause.Occur.SHOULD);
            s.end();
        }
        BooleanQuery q = b.build();
        return q.clauses().size() == 1 ? q.clauses().get(0).query() : q;
    }

    static void run(Path dir, int threads, int[] tops, int runs, int warmup, boolean split) throws Exception {
        List<String> queries = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8)).lines().toList();
        ExecutorService pool = threads > 1 ? Executors.newFixedThreadPool(threads) : null;
        try (Directory d = FSDirectory.open(dir); DirectoryReader r = DirectoryReader.open(d)) {
            IndexSearcher s = new IndexSearcher(r, pool) {
                // Lucene's own division, or one that also cuts segments, which it can do but leaves off.
                @Override protected LeafSlice[] slices(List<LeafReaderContext> leaves) { return split ? IndexSearcher.slices(leaves, Math.max(1, (r.maxDoc() + threads - 1) / threads), 5, true) : super.slices(leaves); }
            };
            s.setSimilarity(new BM25Similarity(1.2f, 0.75f)); s.setQueryCache(null);
            CollectionStatistics c = s.collectionStatistics("text");
            System.out.printf("{\"version\":\"%s\",\"java\":\"%s\",\"segments\":%d,\"slices\":%d,\"docs\":%d,\"words\":%d}%n", org.apache.lucene.util.Version.LATEST, Runtime.version(), r.leaves().size(), s.getSlices().length, c.docCount(), c.sumTotalTermFreq());
            Query[] parsed = new Query[queries.size()];
            for (int i = 0; i < parsed.length; i++) parsed[i] = parse(queries.get(i));
            // All queries in turn, so that the compiler sees the mix and not one shape.
            for (int i = 0; i < warmup; i++) for (Query q : parsed) for (int k : tops) search(s, q, k);
            for (int k : tops) for (int i = 0; i < parsed.length; i++) {
                long[] took = new long[runs]; Object[] got = null;
                for (int j = 0; j < runs; j++) { long t = System.nanoTime(); got = search(s, parsed[i], k); took[j] = System.nanoTime() - t; }
                StringBuilder o = new StringBuilder("{\"query\":" + i + ",\"top\":" + k + ",\"us\":[");
                for (int j = 0; j < runs; j++) o.append(j > 0 ? "," : "").append(took[j] / 1000);
                o.append("],\"ids\":").append(Arrays.toString((long[]) got[0])).append(",\"scores\":").append(Arrays.toString((float[]) got[1]));
                System.out.println(o.append("}"));
            }
        }
        if (pool != null) pool.shutdown();
    }
    /** The ids and scores of the best rows. Counting stops at once: nobody asked how many rows match. */
    static Object[] search(IndexSearcher s, Query q, int k) throws IOException {
        ScoreDoc[] hits = s.search(q, new TopScoreDocCollectorManager(k, null, 1)).scoreDocs;
        long[] ids = new long[hits.length]; float[] scores = new float[hits.length];
        List<LeafReaderContext> leaves = s.getIndexReader().leaves();
        for (int i = 0; i < hits.length; i++) {
            LeafReaderContext leaf = leaves.get(ReaderUtil.subIndex(hits[i].doc, leaves));
            NumericDocValues id = leaf.reader().getNumericDocValues("id"); id.advanceExact(hits[i].doc - leaf.docBase);
            ids[i] = id.longValue(); scores[i] = hits[i].score;
        }
        return new Object[] {ids, scores};
    }

    public static void main(String[] a) throws Exception {
        Path dir = Paths.get(a[1]);
        switch (a[0]) {
            case "build" -> build(dir, Integer.parseInt(a[2]));
            case "merge" -> { try (Directory d = FSDirectory.open(dir); IndexWriter w = new IndexWriter(d, config())) { w.forceMerge(1); } }
            case "run" -> run(dir, Integer.parseInt(a[2]), Arrays.stream(a[3].split(",")).mapToInt(Integer::parseInt).toArray(), Integer.parseInt(a[4]), Integer.parseInt(a[5]), a[6].equals("split"));
            default -> throw new IllegalArgumentException(a[0]);
        }
    }
}
