CREATE ROLE escence_app LOGIN PASSWORD 'escence_app_dev'
    NOSUPERUSER NOCREATEDB NOCREATEROLE;

GRANT CONNECT ON DATABASE escence TO escence_app;

CREATE DATABASE escence_test OWNER escence_migrator;
GRANT CONNECT ON DATABASE escence_test TO escence_app;
