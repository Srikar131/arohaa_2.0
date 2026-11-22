-- =====================================================================
-- 002_call_billing_guard.sql
-- Calls that run out of money mid-call (FR-43, ADR-005, SG4-1).
--
-- Apply once as arohha_owner, after 001:
--     psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f 002_call_billing_guard.sql
--
-- 1. A new call status, ENDED_LOW_BALANCE: the call was answered and then ended because the next
--    pulse could not be reserved. It is billed for the pulses it used. It is not a never-answered
--    status, so the balance rebuild holds its money back until it settles (SC-284).
-- 2. A call that reserved a pulse can never be recorded as never answered. The rebuild trusts a
--    never-answered status with no persisted pulses to hold back nothing, so the database itself
--    must refuse the two ways that trust could be broken:
--      * a never-answered status on a row with persisted pulses, or pulses lowered afterwards;
--      * the runtime role writing a never-answered status over a call that was answered. A call
--        refused for want of balance is recorded by the billing role, which holds Redis's verdict
--        that nothing was reserved.
-- =====================================================================

BEGIN;

ALTER TABLE call_sessions DROP CONSTRAINT call_sessions_call_status_check;
ALTER TABLE call_sessions ADD CONSTRAINT call_sessions_call_status_check CHECK (call_status IN (
    'QUEUED_COMPLIANCE_VERIFIED', 'BLOCKED_BY_COMPLIANCE', 'RINGING', 'IN_PROGRESS',
    'COMPLETED_RESOLVED', 'ESCALATED_NEEDS_YOU', 'MISSED_1601_WA_SENT', 'NO_ANSWER',
    'BYPASSED_TO_HUMAN', 'REJECTED_INSUFFICIENT_FUNDS', 'ENDED_LOW_BALANCE', 'FAILED'
));

-- The never-answered statuses, in one place. arohha_call_could_have_reserved (001) lists the same
-- five; a call in one of them with no persisted pulses holds back nothing in a rebuild.
CREATE FUNCTION arohha_call_never_answered(p_status VARCHAR) RETURNS BOOLEAN
LANGUAGE sql IMMUTABLE
AS $$
    SELECT p_status IN (
        'QUEUED_COMPLIANCE_VERIFIED', 'BLOCKED_BY_COMPLIANCE', 'NO_ANSWER',
        'MISSED_1601_WA_SENT', 'REJECTED_INSUFFICIENT_FUNDS'
    );
$$;
REVOKE ALL ON FUNCTION arohha_call_never_answered(VARCHAR) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION arohha_call_never_answered(VARCHAR) TO arohha_app, arohha_platform;

-- Holds on INSERT and UPDATE, for every role.
ALTER TABLE call_sessions ADD CONSTRAINT ck_calls_reserved_means_answered
    CHECK (reserved_pulses = 0 OR NOT arohha_call_never_answered(call_status));

CREATE FUNCTION arohha_guard_call_never_answered() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.reserved_pulses < OLD.reserved_pulses THEN
        RAISE EXCEPTION 'call_sessions: reserved_pulses is never lowered (FR-43)'
            USING ERRCODE = 'AH006';
    END IF;
    IF arohha_call_never_answered(NEW.call_status)
        AND NOT arohha_call_never_answered(OLD.call_status)
        AND OLD.call_status <> 'RINGING'
        AND current_user = 'arohha_app'
    THEN
        RAISE EXCEPTION 'call_sessions: an answered call cannot be recorded as never answered (FR-43)'
            USING ERRCODE = 'AH006';
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION arohha_guard_call_never_answered() FROM PUBLIC;
CREATE TRIGGER trg_call_never_answered_guard
    BEFORE UPDATE OF call_status, reserved_pulses ON call_sessions
    FOR EACH ROW EXECUTE FUNCTION arohha_guard_call_never_answered();
ALTER TABLE call_sessions ENABLE ALWAYS TRIGGER trg_call_never_answered_guard;

COMMIT;
