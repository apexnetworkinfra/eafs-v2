# Secret files — not supplied or generated
Create postgres_admin_password, migrator_password and runtime_password privately only after approval. Use three different strong single-line values, directory0700/files0600. Never commit their contents. Put the corresponding URL-encoded passwords into private DSNs, or use correctly quoted libpq conninfo. Do not print DSNs with `docker compose config`; use `config --quiet`.
Keep JOINING_DATA_KEY separately escrowed, encrypted and versioned with backup records. Fresh production uses a fresh key; no local records or keys are imported.
