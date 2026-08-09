# Scheduler Execution Lifecycle Design

## Goal

Make long-running scheduler jobs report one accurate execution lifecycle: live progress while running, a terminal status and duration on completion, and a failure only when progress has genuinely stopped.

## Confirmed Cause

The research full-history run completed successfully in about 8,078 seconds. Its manually-created `running` execution record was nevertheless marked failed after 30 minutes because zombie detection compared the immutable `timestamp` instead of the progress heartbeat `updated_at`. The completion listener only searched running records created within five minutes, so it inserted a separate success record after this long run.

## Design

### Backend lifecycle

- Use `updated_at` as the execution heartbeat. Any progress update refreshes it.
- The zombie detector only marks a `running` record failed if its heartbeat is older than 30 minutes.
- When a zombie is marked failed, record `completed_at` and `execution_time` calculated from its start timestamp.
- Completion callbacks close the newest still-running record for the job without a five-minute creation window. They set terminal status, `completed_at`, `execution_time`, result/error details, and final progress.
- The completed execution record keeps its `is_manual` flag; no additional terminal record is inserted for the same run.

### Execution detail UI

- Opening a detail dialog starts the existing five-second refresh loop even if the execution-history dialog is not open.
- Each refresh reloads the selected execution by ID and replaces `currentExecution`, so progress and final status change without closing the dialog.
- A running execution displays elapsed time derived from its start timestamp. A terminal execution displays persisted `execution_time`.
- Closing both history and detail dialogs stops the refresh loop.

## Error Handling

- A genuinely stalled job remains failed after 30 minutes without a heartbeat, but its visible duration is preserved.
- Completion after a record has already been marked terminal does not overwrite that terminal record; it creates no duplicate history entry.

## Verification

- Unit tests cover heartbeat-based zombie selection, long-running record completion, persisted failure duration, and no duplicate terminal record.
- UI tests or focused component assertions cover detail refresh selection replacement and elapsed-time fallback.
- A deployed one-day research sync verifies progress reaches a terminal record with a duration.
