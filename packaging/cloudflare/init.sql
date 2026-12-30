-- Google's public Iceberg tables. The Worker answers as their catalog; files are read from Google's buckets.
ATTACH '' AS google (
    TYPE iceberg,
    URI 'http://catalog.internal',
    AUTHORIZATION_TYPE 'none',
    ACCESS_DELEGATION_MODE 'none',
    READ_ONLY
);
