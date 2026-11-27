BEGIN;
SET LOCAL lock_timeout='5s';
-- Live Attendance (Milestone 2): office location per branch for distance and the
-- "Out of range" tag. Punches outside the radius are allowed and only flagged.
ALTER TABLE branches ADD COLUMN latitude numeric CHECK(latitude IS NULL OR latitude BETWEEN -90 AND 90);
ALTER TABLE branches ADD COLUMN longitude numeric CHECK(longitude IS NULL OR longitude BETWEEN -180 AND 180);
ALTER TABLE branches ADD COLUMN geofence_m integer NOT NULL DEFAULT 150 CHECK(geofence_m BETWEEN 20 AND 5000);
ALTER TABLE branches ADD CONSTRAINT branch_location_pair CHECK((latitude IS NULL)=(longitude IS NULL));
INSERT INTO schema_migrations(version) VALUES(19);
COMMIT;
