"""Preserve every original attendance/evidence column across additive migrations."""
def attendance_snapshot(conn,original_columns=None):
    columns={table:[r[0] for r in conn.execute("SELECT attname FROM pg_attribute WHERE attrelid=%s::regclass AND attnum>0 AND NOT attisdropped ORDER BY attnum",(table,))] for table in ('attendance','duty_reports')}
    original=original_columns or columns
    for table in columns:
        if not set(original[table]).issubset(columns[table]):
            raise AssertionError('Migration removed original columns from '+table)
    rows=conn.execute("""SELECT
      (SELECT jsonb_object_agg(key,value) FROM jsonb_each(to_jsonb(a)) WHERE key=ANY(%s)),
      (SELECT jsonb_object_agg(key,value) FROM jsonb_each(to_jsonb(d)) WHERE key=ANY(%s))
      FROM attendance a JOIN duty_reports d ON d.attendance_id=a.id ORDER BY a.id,d.id""",(original['attendance'],original['duty_reports'])).fetchall()
    return original,rows
