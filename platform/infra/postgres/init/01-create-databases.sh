#!/usr/bin/env bash
# Runs once, on first initialization of an empty data volume.
# Creates the isolated test and E2E databases next to the dev database ($POSTGRES_DB).
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-'EOSQL'
	CREATE DATABASE aiscp_test;
	CREATE DATABASE aiscp_e2e;
EOSQL
