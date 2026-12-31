# Blobs, encodings and hashes

Functions over `BLOB` and `BIT`, conversions between bytes and text, and hashes.

## Text and blobs

### encode

`encode(string VARCHAR) → BLOB`

The UTF-8 bytes of a string.

```sql
SELECT encode('né');  -- n\xC3\xA9
```

### decode

`decode(blob BLOB [, on_error VARCHAR]) → VARCHAR`

Reads bytes as UTF-8. For invalid bytes, `on_error` is `'strict'` (default, the query fails), `'replace'` (with `?`), or `'ignore'`.

```sql
SELECT decode('\x6E\xC3\xA9'::BLOB);       -- 'né'
SELECT decode('a\xFFb'::BLOB, 'replace');  -- 'a?b'
```

### octet_length

`octet_length(blob BLOB) → BIGINT`

Number of bytes of a blob or `BIT` value.

```sql
SELECT octet_length('\xAA\xBB'::BLOB);  -- 2
```

### bit_length

`bit_length(string VARCHAR) → BIGINT`

Number of bits: 8 per byte of a string's UTF-8 form, or the length of a `BIT` value.

```sql
SELECT bit_length('né');  -- 24
```

## Encodings

### to_base64

`to_base64(blob BLOB) → VARCHAR`

**Aliases**: `base64`

Encodes as Base64 with padding. For a string with non-ASCII characters, use `to_base64(encode(s))`.

```sql
SELECT to_base64('iceberg'::BLOB);  -- 'aWNlYmVyZw=='
```

### from_base64

`from_base64(string VARCHAR) → BLOB`

Decodes Base64. Fails for malformed input.

```sql
SELECT from_base64('aWNlYmVyZw==');  -- iceberg
```

### hex

`hex(value VARCHAR | BLOB | HUGEINT) → VARCHAR`

**Aliases**: `to_hex`

Hexadecimal form of the bytes of a string or blob, or of an integer without leading zeros. Negative integers are written in 64-bit two's complement, here and in `bin`.

```sql
SELECT hex('ice');  -- '696365'
SELECT hex(255);    -- 'FF'
```

### unhex

`unhex(string VARCHAR) → BLOB`

**Aliases**: `from_hex`

Decodes hexadecimal digits of either case. An odd number of digits gets a leading zero.

```sql
SELECT unhex('696365');  -- ice
```

### bin

`bin(value VARCHAR | HUGEINT) → VARCHAR`

**Aliases**: `to_binary`

Binary form of the bytes of a string, or of an integer without leading zeros.

```sql
SELECT bin(10);   -- '1010'
SELECT bin('a');  -- '01100001'
```

### unbin

`unbin(string VARCHAR) → BLOB`

**Aliases**: `from_binary`

Decodes binary digits.

```sql
SELECT unbin('01100001');  -- a
```

### url_encode

`url_encode(string VARCHAR) → VARCHAR`

Percent-encodes everything but letters, digits and `-_.~`.

```sql
SELECT url_encode('a b/ü');  -- 'a%20b%2F%C3%BC'
```

### url_decode

`url_decode(string VARCHAR) → VARCHAR`

Decodes percent-encoded text.

```sql
SELECT url_decode('a%20b%2F%C3%BC');  -- 'a b/ü'
```

### from_big_endian_64

`from_big_endian_64(blob BLOB) → BIGINT`

Reads 8 bytes, highest first, as a signed integer. Not in DuckDB; the same as in Trino.

```sql
SELECT from_big_endian_64('\x00\x00\x00\x00\x00\x00\x01\x00'::BLOB);  -- 256
```

## Hashes

### hash

`hash(value ANY, ...) → UBIGINT`

64-bit non-cryptographic hash of one or more values, with DuckDB's algorithm. `NULL` has a hash too. `GEOMETRY` values hash by their WKB bytes (`hash(st_aswkb(g))`), and `VARIANT` values by their canonical comparator key. `GEOGRAPHY` cannot be hashed.

```sql
SELECT hash('iceberg');              -- 1848623412944448061
SELECT hash(1, 'a') = hash('a', 1);  -- false
```

### md5

`md5(value VARCHAR | BLOB) → VARCHAR`

MD5 as 32 hexadecimal digits.

```sql
SELECT md5('iceberg');  -- '46ebfdc1519946f436cd1081b525d98f'
```

### md5_number

`md5_number(value VARCHAR | BLOB) → UHUGEINT`

MD5 as a 128-bit integer. `md5_number_lower` and `md5_number_upper` return its halves as `UBIGINT`.

```sql
SELECT md5_number('iceberg');  -- 191207096644941655793208758763209485126
```

| Function | Returns | Description | Example |
|---|---|---|---|
| `md5_number_lower(value)` | UBIGINT | Lower 64 bits | `md5_number_lower('iceberg')` → `10365357478854577462` |
| `md5_number_upper(value)` | UBIGINT | Upper 64 bits | `md5_number_upper('iceberg')` → `17601924770050206534` |

### sha1

`sha1(value VARCHAR | BLOB) → VARCHAR`

SHA-1 as 40 hexadecimal digits.

```sql
SELECT sha1('iceberg');  -- '8ad922a4f55f7deb6faffb802b0cc88e1fa7fb37'
```

### sha256

`sha256(value VARCHAR | BLOB) → VARCHAR`

SHA-256 as 64 hexadecimal digits.

```sql
SELECT sha256('iceberg');
-- '3df2151b4a7a502b64c48670c9b276cd1a5008f09c5864bb902ef38626e5ddba'
```

### xxhash64

`xxhash64(value VARCHAR | BLOB) → BLOB`

XXH64 with seed 0 as 8 bytes, highest first. Not in DuckDB; the same as in Trino. `from_big_endian_64(xxhash64(x))` gives it as an integer.

```sql
SELECT xxhash64('iceberg');                      -- \x90o\xCFw!\xF4K\x95
SELECT from_big_endian_64(xxhash64('iceberg'));  -- -8038978699255329899
```

## Bit strings

`BIT` values hold up to 100,000,000 bits and exist only within queries. They support `&`, `|`, `~`, `<<`, `>>` and [`xor`](numeric.md#xor); bits are numbered from 0 at the left. The aggregates [`bit_and`](aggregate.md#bit_and) and [`bitstring_agg`](aggregate.md#bitstring_agg) are on the aggregates page.

### bitstring

`bitstring(bits VARCHAR | BIT, length INTEGER) → BIT`

Pads with zeros on the left to `length` bits. Fails if there are more bits than that.

```sql
SELECT bitstring('1010', 8);  -- 00001010
```

### get_bit

`get_bit(bits BIT, index INTEGER) → INTEGER`

The bit at `index`, from 0 at the left.

```sql
SELECT get_bit('0110'::BIT, 1);  -- 1
```

### set_bit

`set_bit(bits BIT, index INTEGER, value INTEGER) → BIT`

Returns the bit string with the bit at `index` set to 0 or 1.

```sql
SELECT set_bit('0110'::BIT, 0, 1);  -- 1110
```

### bit_position

`bit_position(search BIT, bits BIT) → INTEGER`

Position of the first occurrence of `search`, from 1, or 0 if there is none.

```sql
SELECT bit_position('10'::BIT, '0110'::BIT);  -- 3
```

### bit_count

`bit_count(value BIT | BIGINT) → BIGINT or TINYINT`

Number of bits that are set, in a bit string or in the two's complement form of an integer at the width of its type.

```sql
SELECT bit_count('0110'::BIT);  -- 2
SELECT bit_count(255);          -- 8
```
