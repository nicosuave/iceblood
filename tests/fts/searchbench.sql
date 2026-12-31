-- SearchBench's 92 queries (https://github.com/quickwit-oss/searchbench at 1c980fe, Apache-2.0) for searchbench.py. Tags, order and shape are
-- those of its clickhouse/queries.sql; only the word functions differ, and Q33 to Q53 are its Elasticsearch queries in SQL.
--
-- iceblood has functions for words, prefixes, words with errors and phrases, but none for a pattern of a whole word or for words near each other.
-- What asks for a regular expression or a wildcard is therefore one over the text, also where a prefix would say the same:
-- Q13 (within two words), Q16 to Q19, Q25, Q26, Q27, Q58, Q74, Q82, Q87. "2 of 4" (Q09, Q42) is written out, as for ClickHouse.
-- Q43, Q44, Q45 and Q51 find the right rows, but rank them by their words: Lucene counts how often the phrase occurs. They are tagged `other-score`.
-- Q46 to Q50 rank by the words that a pattern matches, which bm25 can't. Elasticsearch gives all rows of Q46, Q47 and Q50 the same score.

-- Q01 task=count filter=term freq=hi
SELECT count() FROM otel_logs WHERE hasToken(Body, 'error');
-- Q02 task=count filter=term freq=lo
SELECT count() FROM otel_logs WHERE hasToken(Body, 'payment');
-- Q03 task=count filter=and freq=hi (AND, 2 tokens)
SELECT count() FROM otel_logs WHERE hasAllTokens(Body, 'failed order');
-- Q04 task=count filter=and freq=hi (AND, 4 tokens)
SELECT count() FROM otel_logs WHERE hasAllTokens(Body, 'failed charge card cache');
-- Q05 task=count filter=and freq=lo (AND, 8 tokens)
SELECT count() FROM otel_logs WHERE hasAllTokens(Body, 'failed send order confirmation email service expected post');
-- Q06 task=count filter=or freq=hi (OR, 2 tokens)
SELECT count() FROM otel_logs WHERE hasAnyTokens(Body, 'error failed');
-- Q07 task=count filter=or freq=hi (OR, 4 tokens)
SELECT count() FROM otel_logs WHERE hasAnyTokens(Body, 'connection request conversion post');
-- Q08 task=count filter=or freq=mid (OR, 8 tokens)
SELECT count() FROM otel_logs WHERE hasAnyTokens(Body, 'payment exception refused send confirmation email expected deadline');
-- Q09 task=count filter=or,minmatch freq=hi (>=2 of 4)
SELECT count() FROM otel_logs WHERE (hasAllTokens(Body, 'error failed') OR hasAllTokens(Body, 'error charge') OR hasAllTokens(Body, 'error cache') OR hasAllTokens(Body, 'failed charge') OR hasAllTokens(Body, 'failed cache') OR hasAllTokens(Body, 'charge cache'));
-- Q10 task=count filter=phrase freq=mid (phrase, 2 tokens)
SELECT count() FROM otel_logs WHERE hasPhrase(Body, 'place order');
-- Q11 task=count filter=phrase freq=mid (phrase, 4 tokens)
SELECT count() FROM otel_logs WHERE hasPhrase(Body, 'failed to place order');
-- Q12 task=count filter=phrase freq=lo (phrase, 8 tokens)
SELECT count() FROM otel_logs WHERE hasPhrase(Body, 'post to email service expected 200 got 500');
-- Q13 task=count filter=phrase,proximity freq=hi (failed within 2 of order)
SELECT count() FROM otel_logs WHERE regexp_matches(lower(Body), '(^|[^a-z0-9])(failed([^a-z0-9]+[a-z0-9]+){0,2}[^a-z0-9]+order|order[^a-z0-9]+failed)($|[^a-z0-9])');
-- Q14 task=count filter=phrase,or freq=hi (phrase OR term)
SELECT count() FROM otel_logs WHERE hasPhrase(Body, 'failed to place order') OR hasToken(Body, 'charge');
-- Q15 task=count filter=phrase,and freq=mid (phrase AND term)
SELECT count() FROM otel_logs WHERE hasPhrase(Body, 'failed to place order') AND hasToken(Body, 'charge');
-- Q16 task=count filter=regexp freq=hi (charg.*)
SELECT count() FROM otel_logs WHERE regexp_matches(lower(Body), '(^|[^a-z0-9])charg[a-z0-9]*($|[^a-z0-9])');
-- Q17 task=count filter=regexp freq=hi (ord.*)
SELECT count() FROM otel_logs WHERE regexp_matches(lower(Body), '(^|[^a-z0-9])ord[a-z0-9]*($|[^a-z0-9])');
-- Q18 task=count filter=regexp freq=mid (conn.*)
SELECT count() FROM otel_logs WHERE regexp_matches(lower(Body), '(^|[^a-z0-9])conn[a-z0-9]*($|[^a-z0-9])');
-- Q19 task=count filter=regexp freq=hi (single-char wildcard mid: c.che -> cache)
SELECT count() FROM otel_logs WHERE regexp_matches(lower(Body), '(^|[^a-z0-9])c[a-z0-9]che($|[^a-z0-9])');
-- Q20 task=count filter=prefix freq=mid (conn)
SELECT count() FROM otel_logs WHERE hasTokenPrefix(Body, 'conn');
-- Q21 task=count filter=prefix freq=hi (charg)
SELECT count() FROM otel_logs WHERE hasTokenPrefix(Body, 'charg');
-- Q22 task=count filter=fuzzy freq=mid (levenshtein distance 1)
SELECT count() FROM otel_logs WHERE hasTokenFuzzy(Body, 'connection', 1);
-- Q23 task=count filter=fuzzy freq=mid (levenshtein distance 2)
SELECT count() FROM otel_logs WHERE hasTokenFuzzy(Body, 'connection', 2);
-- Q24 task=count filter=fuzzy,prefix freq=mid (levenshtein-2 AND prefix, same 'conn' root)
SELECT count() FROM otel_logs WHERE hasTokenFuzzy(Body, 'connection', 2) AND hasTokenPrefix(Body, 'conn');
-- Q25 task=count filter=like freq=mid (prefix wildcard conn%)
SELECT count() FROM otel_logs WHERE regexp_matches(lower(Body), '(^|[^a-z0-9])conn');
-- Q26 task=count filter=like freq=hi (suffix wildcard %tion)
SELECT count() FROM otel_logs WHERE regexp_matches(lower(Body), 'tion($|[^a-z0-9])');
-- Q27 task=count filter=like freq=mid (middle wildcard %nnec%)
SELECT count() FROM otel_logs WHERE lower(Body) LIKE '%nnec%';
-- Q28 task=count filter=and,negation freq=hi (error but NOT cache)
SELECT count() FROM otel_logs WHERE hasToken(Body, 'error') AND NOT hasToken(Body, 'cache');
-- Q29 task=count filter=or,negation freq=hi (error/failed, excluding charge)
SELECT count() FROM otel_logs WHERE hasAnyTokens(Body, 'error failed') AND NOT hasToken(Body, 'charge');
-- Q30 task=count filter=term,window freq=hi (term + Timestamp BETWEEN 6h)
SELECT count() FROM otel_logs WHERE hasToken(Body, 'error') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 06:00:00';
-- Q31 task=count filter=and,window freq=hi (term + service + Timestamp BETWEEN 6h)
SELECT count() FROM otel_logs WHERE ServiceName = 'frontend' AND hasToken(Body, 'failed') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 06:00:00';
-- Q32 task=count filter=or,window freq=mid (8-token OR within a BETWEEN 6h window)
SELECT count() FROM otel_logs WHERE hasAnyTokens(Body, 'payment exception refused send confirmation email expected deadline') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 06:00:00';
-- Q33 task=top_k filter=term freq=hi
SELECT Timestamp, ServiceName, Body, bm25(Body, 'charge') AS score FROM otel_logs WHERE hasToken(Body, 'charge') ORDER BY score DESC LIMIT 100;
-- Q34 task=top_k filter=term freq=mid
SELECT Timestamp, ServiceName, Body, bm25(Body, 'connection') AS score FROM otel_logs WHERE hasToken(Body, 'connection') ORDER BY score DESC LIMIT 100;
-- Q35 task=top_k filter=term freq=lo
SELECT Timestamp, ServiceName, Body, bm25(Body, 'payment') AS score FROM otel_logs WHERE hasToken(Body, 'payment') ORDER BY score DESC LIMIT 100;
-- Q36 task=top_k filter=and freq=hi (AND, 2 tokens)
SELECT Timestamp, ServiceName, Body, bm25(Body, 'failed order') AS score FROM otel_logs WHERE hasAllTokens(Body, 'failed order') ORDER BY score DESC LIMIT 100;
-- Q37 task=top_k filter=and freq=hi (AND, 4 tokens)
SELECT Timestamp, ServiceName, Body, bm25(Body, 'failed charge card cache') AS score FROM otel_logs WHERE hasAllTokens(Body, 'failed charge card cache') ORDER BY score DESC LIMIT 100;
-- Q38 task=top_k filter=and freq=lo (AND, 8 tokens)
SELECT Timestamp, ServiceName, Body, bm25(Body, 'failed send order confirmation email service expected post') AS score FROM otel_logs WHERE hasAllTokens(Body, 'failed send order confirmation email service expected post') ORDER BY score DESC LIMIT 100;
-- Q39 task=top_k filter=or freq=hi (OR, 2 tokens)
SELECT Timestamp, ServiceName, Body, bm25(Body, 'error failed') AS score FROM otel_logs WHERE hasAnyTokens(Body, 'error failed') ORDER BY score DESC LIMIT 100;
-- Q40 task=top_k filter=or freq=hi (OR, 4 tokens)
SELECT Timestamp, ServiceName, Body, bm25(Body, 'connection request conversion post') AS score FROM otel_logs WHERE hasAnyTokens(Body, 'connection request conversion post') ORDER BY score DESC LIMIT 100;
-- Q41 task=top_k filter=or freq=mid (OR, 8 tokens)
SELECT Timestamp, ServiceName, Body, bm25(Body, 'payment exception refused send confirmation email expected deadline') AS score FROM otel_logs WHERE hasAnyTokens(Body, 'payment exception refused send confirmation email expected deadline') ORDER BY score DESC LIMIT 100;
-- Q42 task=top_k filter=or,minmatch freq=hi (>=2 of 4)
SELECT Timestamp, ServiceName, Body, bm25(Body, 'error failed charge cache') AS score FROM otel_logs WHERE (hasAllTokens(Body, 'error failed') OR hasAllTokens(Body, 'error charge') OR hasAllTokens(Body, 'error cache') OR hasAllTokens(Body, 'failed charge') OR hasAllTokens(Body, 'failed cache') OR hasAllTokens(Body, 'charge cache')) ORDER BY score DESC LIMIT 100;
-- Q43 task=top_k filter=phrase freq=mid (phrase, 2 tokens) other-score
SELECT Timestamp, ServiceName, Body, bm25(Body, 'place order') AS score FROM otel_logs WHERE hasPhrase(Body, 'place order') ORDER BY score DESC LIMIT 100;
-- Q44 task=top_k filter=phrase freq=mid (phrase, 4 tokens) other-score
SELECT Timestamp, ServiceName, Body, bm25(Body, 'failed to place order') AS score FROM otel_logs WHERE hasPhrase(Body, 'failed to place order') ORDER BY score DESC LIMIT 100;
-- Q45 task=top_k filter=phrase freq=lo (phrase, 8 tokens) other-score
SELECT Timestamp, ServiceName, Body, bm25(Body, 'post to email service expected 200 got 500') AS score FROM otel_logs WHERE hasPhrase(Body, 'post to email service expected 200 got 500') ORDER BY score DESC LIMIT 100;
-- Q46 task=top_k filter=regexp freq=mid (conn.*)
UNSUPPORTED: bm25 ranks by exact words or stems, not by the words that a pattern matches
-- Q47 task=top_k filter=prefix freq=hi (charg)
UNSUPPORTED: bm25 ranks by exact words or stems, not by the words that a pattern matches
-- Q48 task=top_k filter=fuzzy freq=mid (levenshtein distance 1)
UNSUPPORTED: bm25 ranks by exact words or stems, not by the words that a pattern matches
-- Q49 task=top_k filter=fuzzy freq=mid (levenshtein distance 2)
UNSUPPORTED: bm25 ranks by exact words or stems, not by the words that a pattern matches
-- Q50 task=top_k filter=like freq=mid (prefix wildcard conn%)
UNSUPPORTED: bm25 ranks by exact words or stems, not by the words that a pattern matches
-- Q51 task=top_k filter=phrase,or freq=hi (phrase OR term) other-score
SELECT Timestamp, ServiceName, Body, bm25(Body, 'failed to place order charge') AS score FROM otel_logs WHERE (hasPhrase(Body, 'failed to place order') OR hasToken(Body, 'charge')) ORDER BY score DESC LIMIT 100;
-- Q52 task=top_k filter=and,negation freq=hi (error but NOT cache)
SELECT Timestamp, ServiceName, Body, bm25(Body, 'error') AS score FROM otel_logs WHERE hasToken(Body, 'error') AND NOT hasToken(Body, 'cache') ORDER BY score DESC LIMIT 100;
-- Q53 task=top_k filter=and,window freq=hi (term + service + Timestamp BETWEEN 6h)
SELECT Timestamp, ServiceName, Body, bm25(Body, 'charge') AS score FROM otel_logs WHERE ServiceName = 'payment' AND hasToken(Body, 'charge') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 06:00:00' ORDER BY score DESC LIMIT 100;
-- Q54 task=group_by filter=or freq=hi (key=SeverityText, ordered)
SELECT SeverityText, count() AS cnt FROM otel_logs WHERE hasAnyTokens(Body, 'error failed') GROUP BY SeverityText ORDER BY cnt DESC;
-- Q55 task=group_by filter=term freq=hi (key=SeverityText, ordered)
SELECT SeverityText, count() AS cnt FROM otel_logs WHERE hasToken(Body, 'charge') GROUP BY SeverityText ORDER BY cnt DESC;
-- Q56 task=group_by filter=and freq=hi (key=SeverityText, NO order by)
SELECT SeverityText, count() AS cnt FROM otel_logs WHERE hasAllTokens(Body, 'failed order') GROUP BY SeverityText;
-- Q57 task=group_by filter=or freq=hi (key=ScopeName, top 20 ordered)
SELECT ScopeName, count() AS cnt FROM otel_logs WHERE hasAnyTokens(Body, 'error failed') GROUP BY ScopeName ORDER BY cnt DESC LIMIT 20;
-- Q58 task=group_by filter=regexp freq=hi (key=ScopeName)
SELECT ScopeName, count() AS cnt FROM otel_logs WHERE regexp_matches(lower(Body), '(^|[^a-z0-9])charg[a-z0-9]*($|[^a-z0-9])') GROUP BY ScopeName ORDER BY cnt DESC LIMIT 20;
-- Q59 task=group_by filter=fuzzy freq=mid (key=ScopeName)
SELECT ScopeName, count() AS cnt FROM otel_logs WHERE hasTokenFuzzy(Body, 'connection', 1) GROUP BY ScopeName ORDER BY cnt DESC LIMIT 20;
-- Q60 task=group_by filter=or freq=hi (key=ScopeName, NO order by)
SELECT ScopeName, count() AS cnt FROM otel_logs WHERE hasAnyTokens(Body, 'error failed') GROUP BY ScopeName;
-- Q61 task=group_by filter=term freq=hi (key=minute)
SELECT date_trunc('minute', Timestamp) AS minute, count() AS cnt FROM otel_logs WHERE hasToken(Body, 'error') GROUP BY minute ORDER BY minute;
-- Q62 task=group_by filter=and freq=hi (key=minute)
SELECT date_trunc('minute', Timestamp) AS minute, count() AS cnt FROM otel_logs WHERE hasAllTokens(Body, 'failed order') GROUP BY minute ORDER BY minute;
-- Q63 task=group_by filter=phrase freq=mid (key=minute)
SELECT date_trunc('minute', Timestamp) AS minute, count() AS cnt FROM otel_logs WHERE hasPhrase(Body, 'failed to place order') GROUP BY minute ORDER BY minute;
-- Q64 task=group_by filter=or freq=hi (key=minute)
SELECT date_trunc('minute', Timestamp) AS minute, count() AS cnt FROM otel_logs WHERE hasAnyTokens(Body, 'error failed charge') GROUP BY minute ORDER BY minute;
-- Q65 task=group_by filter=term freq=hi (key=minute, NO order by)
SELECT date_trunc('minute', Timestamp) AS minute, count() AS cnt FROM otel_logs WHERE hasToken(Body, 'error') GROUP BY minute;
-- Q66 task=group_by filter=and freq=hi (key=SeverityText, Body term + indexed service)
SELECT SeverityText, count() AS cnt FROM otel_logs WHERE ServiceName = 'frontend' AND hasToken(Body, 'failed') GROUP BY SeverityText ORDER BY cnt DESC;
-- Q67 task=group_by filter=or freq=hi (two keys: SeverityText, ScopeName)
SELECT SeverityText, ScopeName, count() AS cnt FROM otel_logs WHERE hasAnyTokens(Body, 'error failed') GROUP BY SeverityText, ScopeName ORDER BY cnt DESC LIMIT 20;
-- Q68 task=recent filter=and,window freq=hi (recent failed-order logs from checkout)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE ServiceName = 'checkout' AND hasAllTokens(Body, 'failed order') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 00:30:00' ORDER BY Timestamp DESC LIMIT 100;
-- Q69 task=recent filter=or,window freq=hi (recent error/failed/charge, severity>=warn)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE hasAnyTokens(Body, 'error failed charge') AND SeverityNumber >= 13 AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 00:30:00' ORDER BY Timestamp DESC LIMIT 100;
-- Q70 task=recent filter=term,window freq=hi (recent error logs in a 6h window)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE hasToken(Body, 'error') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 06:00:00' ORDER BY Timestamp DESC LIMIT 100;
-- Q71 task=recent filter=phrase,window freq=mid (recent 'failed to place order')
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE hasPhrase(Body, 'failed to place order') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 06:00:00' ORDER BY Timestamp DESC LIMIT 100;
-- Q72 task=recent filter=and,window freq=hi (recent payment charges)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE ServiceName = 'payment' AND hasToken(Body, 'charge') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 00:30:00' ORDER BY Timestamp DESC LIMIT 100;
-- Q73 task=recent filter=window (pure time-series tail: recent cart logs, no text search)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE ServiceName = 'cart' AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 00:30:00' ORDER BY Timestamp DESC LIMIT 100;
-- Q74 task=recent filter=regexp,window freq=hi (recent charg* logs in a 6h window)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE regexp_matches(lower(Body), '(^|[^a-z0-9])charg[a-z0-9]*($|[^a-z0-9])') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 06:00:00' ORDER BY Timestamp DESC LIMIT 100;
-- Q75 task=recent filter=or,window freq=mid (recent connection/request/conversion logs)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE hasAnyTokens(Body, 'connection request conversion') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 00:30:00' ORDER BY Timestamp DESC LIMIT 100;
-- Q76 task=recent filter=and,window freq=hi (checkout failed&order, NO order by)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE ServiceName = 'checkout' AND hasAllTokens(Body, 'failed order') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 00:30:00' LIMIT 100;
-- Q77 task=recent filter=or,window freq=hi (error/failed/charge sev>=warn, NO order by)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE hasAnyTokens(Body, 'error failed charge') AND SeverityNumber >= 13 AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 00:30:00' LIMIT 100;
-- Q78 task=recent filter=term,window freq=hi (error 6h, NO order by)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE hasToken(Body, 'error') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 06:00:00' LIMIT 100;
-- Q79 task=recent filter=phrase,window freq=mid (failed to place order 6h, NO order by)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE hasPhrase(Body, 'failed to place order') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 06:00:00' LIMIT 100;
-- Q80 task=recent filter=and,window freq=hi (payment charges, NO order by)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE ServiceName = 'payment' AND hasToken(Body, 'charge') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 00:30:00' LIMIT 100;
-- Q81 task=recent filter=window (cart tail, NO order by, no text search)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE ServiceName = 'cart' AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 00:30:00' LIMIT 100;
-- Q82 task=recent filter=regexp,window freq=hi (charg.* 6h, NO order by)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE regexp_matches(lower(Body), '(^|[^a-z0-9])charg[a-z0-9]*($|[^a-z0-9])') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 06:00:00' LIMIT 100;
-- Q83 task=recent filter=or,window freq=mid (connection/request/conversion, NO order by)
SELECT Timestamp, ServiceName, SeverityText, Body FROM otel_logs WHERE hasAnyTokens(Body, 'connection request conversion') AND Timestamp BETWEEN '2025-09-23 00:00:00' AND '2025-09-23 00:30:00' LIMIT 100;
-- Q84 task=join filter=term freq=hi (frontend 'failed' traces that also involve payment)
SELECT count(DISTINCT a.TraceId) FROM otel_logs a JOIN otel_logs b ON a.TraceId = b.TraceId WHERE a.TraceId != '' AND a.ServiceName = 'frontend' AND hasToken(a.Body, 'failed') AND b.ServiceName = 'payment';
-- Q85 task=join filter=or freq=hi
SELECT count(DISTINCT a.TraceId) FROM otel_logs a JOIN otel_logs b ON a.TraceId = b.TraceId WHERE a.TraceId != '' AND hasAnyTokens(a.Body, 'error failed') AND b.ServiceName = 'payment';
-- Q86 task=join filter=phrase freq=mid
SELECT count(DISTINCT a.TraceId) FROM otel_logs a JOIN otel_logs b ON a.TraceId = b.TraceId WHERE a.TraceId != '' AND hasPhrase(a.Body, 'failed to place order') AND b.ServiceName = 'payment';
-- Q87 task=join filter=regexp freq=hi
SELECT count(DISTINCT a.TraceId) FROM otel_logs a JOIN otel_logs b ON a.TraceId = b.TraceId WHERE a.TraceId != '' AND regexp_matches(lower(a.Body), '(^|[^a-z0-9])charg[a-z0-9]*($|[^a-z0-9])') AND b.ServiceName = 'frontend';
-- Q88 task=join filter=and freq=hi (failed&order traces that also involve cart)
SELECT count(DISTINCT a.TraceId) FROM otel_logs a JOIN otel_logs b ON a.TraceId = b.TraceId WHERE a.TraceId != '' AND hasAllTokens(a.Body, 'failed order') AND b.ServiceName = 'cart';
-- Q89 task=join filter=or freq=mid
SELECT count(DISTINCT a.TraceId) FROM otel_logs a JOIN otel_logs b ON a.TraceId = b.TraceId WHERE a.TraceId != '' AND hasAnyTokens(a.Body, 'connection request') AND b.ServiceName = 'frontend';
-- Q90 task=join filter=and freq=hi
SELECT count(DISTINCT a.TraceId) FROM otel_logs a JOIN otel_logs b ON a.TraceId = b.TraceId WHERE a.TraceId != '' AND hasAllTokens(a.Body, 'charge request') AND b.ServiceName = 'frontend';
-- Q91 task=join filter=term freq=hi
SELECT count(DISTINCT a.TraceId) FROM otel_logs a JOIN otel_logs b ON a.TraceId = b.TraceId WHERE a.TraceId != '' AND hasToken(a.Body, 'order') AND b.ServiceName = 'payment';
-- Q92 task=join filter=prefix freq=hi
SELECT count(DISTINCT a.TraceId) FROM otel_logs a JOIN otel_logs b ON a.TraceId = b.TraceId WHERE a.TraceId != '' AND hasTokenPrefix(a.Body, 'charg') AND b.ServiceName = 'frontend';
