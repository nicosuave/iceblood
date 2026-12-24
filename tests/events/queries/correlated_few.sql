-- Correlated count and max over an outer side of three rows, with casts on both sides of the key.
SELECT u.id, (SELECT count(*) FROM big.d.payments p WHERE p.user_ref::BIGINT = u.id::BIGINT AND p.status = 'settled') AS settled,
       (SELECT max(p.created_at) FROM big.d.payments p WHERE p.user_ref::BIGINT = u.id::BIGINT) AS latest
FROM big.d.users u WHERE u.created_at >= TIMESTAMPTZ '2025-11-01 00:00:00+00' AND u.email IN ('user2300001@example.com', 'user2300002@example.com', 'user2399999@example.com') ORDER BY u.id;
