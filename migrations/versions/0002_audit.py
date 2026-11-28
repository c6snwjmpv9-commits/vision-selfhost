"""Append-only audit trail and compact polling indexes."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_jobs_ready", "jobs", ["status", "available"])
    op.create_index(
        "ix_source_account_type", "source_items", ["account_id", "source_type"]
    )
    op.create_index("ix_notification_state", "notifications", ["status"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "CREATE FUNCTION prevent_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'audit is append-only'; END $$"
        )
        op.execute(
            "CREATE TRIGGER preserve_audit BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_change()"
        )
    else:
        for action in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER audit_no_{action} BEFORE {action} ON audit_log BEGIN SELECT RAISE(ABORT,'audit is append-only'); END"
            )


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER preserve_audit ON audit_log")
        op.execute("DROP FUNCTION prevent_audit_change()")
    else:
        for action in ("UPDATE", "DELETE"):
            op.execute(f"DROP TRIGGER audit_no_{action}")
    for index, table in [
        ("ix_jobs_ready", "jobs"),
        ("ix_source_account_type", "source_items"),
        ("ix_notification_state", "notifications"),
    ]:
        op.drop_index(index, table_name=table)
