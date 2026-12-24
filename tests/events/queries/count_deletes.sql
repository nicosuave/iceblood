-- count(*) over 100M rows with 74M position deletes.
SELECT count(*) AS n FROM big.d.visits;
