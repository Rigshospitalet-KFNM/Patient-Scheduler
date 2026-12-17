# Patient-Scheduler
A customized scheduler for patient appointments allowing for easier planning. Made specifically for The Department of clinical physiology nuclear medicine (KFNM) at pet rigshospitalet Denmark


The application is intended for use with very few editing personal and does not currently handle concurrency gracefully.
## Application code

Django models in `infra/models.py` are the stored records and shared status choices.
`infra/scheduling.py` contains the planning and booking functions and queries those models directly.
`infra/planning.py` holds temporary windows, proposed appointments and scheduling errors.
`infra/patients.py` contains shared patient operations. Views use Django QuerySets directly.

The repository adapters, service factory and duplicate patient/scheduling models have been removed.
Existing tables and migration history are unchanged.

## Tests

Install dependencies with `python -m pip install -r requirements-test.txt`, then run `python -m pytest`.
Test settings work without a production `.env` and disable HTTPS redirects and secure-only cookies for the test client.
For a local PostgreSQL connection, set `TEST_DATABASE_URL` in the environment or an optional `.env.test` file:

```text
TEST_DATABASE_URL=postgresql://scheduler_app:your-test-password@localhost:5432/patient_scheduler
```

Django creates a separate database prefixed with `test_`; the test database role needs permission to create databases.
Alternatively, set `TEST_DB_NAME`, `TEST_DB_USER`, `TEST_DB_PASSWORD`, `TEST_DB_HOST` and `TEST_DB_PORT`.
Tests configure booking users and groups explicitly. Application roles are managed through Django's existing permissions.

## Change log

Changes made by the application and Django admin are appended to `patient-scheduler.log`
beside `manage.py`. Each line is JSON containing a timestamp, acting user (or system),
record type and ID, and the changed fields with before/after values. Set `LOG_FILE` in `.env` to choose another path.

Patients, courses, appointments, slots, rooms, weekly hours, overrides and closures are
tracked through model saves, deletes and QuerySet updates (including bulk deactivation).
Entries are written after commit, so rolled-back changes are excluded. Changing only
the automatic `updated_at` timestamp does not create an audit entry.

Patient names, CPR numbers and appointment notes are redacted. IDs and changed field names
still identify which records were affected. Search text, request bodies and passwords are
not added to audit events. Direct SQL and `bulk_create()` imports bypass this model auditing.
The file appends across restarts and has no automatic rotation.
