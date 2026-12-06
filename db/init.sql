-- Extensions live in their own schemas so that names never collide
-- (skycell's ADQL `point`/`circle` against pgSphere's operators).
CREATE SCHEMA IF NOT EXISTS ext_skycell;
CREATE SCHEMA IF NOT EXISTS ext_legacy;
CREATE EXTENSION IF NOT EXISTS skycell SCHEMA ext_skycell;
CREATE EXTENSION IF NOT EXISTS pg_sphere SCHEMA ext_legacy;
CREATE EXTENSION IF NOT EXISTS q3c SCHEMA ext_legacy;
-- Data schemas: `sc` is indexed by skycell, `legacy` by pgSphere + Q3C.
CREATE SCHEMA IF NOT EXISTS sc;
CREATE SCHEMA IF NOT EXISTS legacy;
